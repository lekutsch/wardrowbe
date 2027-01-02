"""A look made by hand gets an AI name and text, like an AI suggestion (Michael, 2027-01-02).

Saving a look in the studio starts a background job that writes headline, highlights and tip,
and uses the headline as the name when the name was left empty. Editing the look rewrites the
text. A name the user typed is never touched.
"""

import asyncio
import json
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
import pytest_asyncio

from app.config import get_settings
from app.models.item import ClothingItem, ItemStatus
from app.services import outfit_summary_service as svc
from app.services.ai_service import TextGenerationResult
from app.utils.outfit_summary import name_for_headline

GENERATE = "app.services.outfit_summary_service.AIService.generate_text"


def _text(headline: str) -> TextGenerationResult:
    content = {"headline": headline, "highlights": ["Calm colors."], "styling_tip": "Tuck it in."}
    return TextGenerationResult(content=json.dumps(content), model="m", endpoint="e")


@pytest_asyncio.fixture
async def items(db_session, test_user):
    made = []
    for item_type in ("shirt", "jeans", "sneakers"):
        item = ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=item_type,
            image_path=f"test/{item_type}.jpg",
            status=ItemStatus.ready,
            primary_color="white",
        )
        db_session.add(item)
        made.append(str(item.id))
    await db_session.commit()
    return made


@pytest.fixture
def background(monkeypatch, session_maker, start_outfit_summary):
    """Saving really starts the job, against the test database."""
    monkeypatch.setattr(svc, "start", start_outfit_summary)
    monkeypatch.setattr("app.api.outfits.session_maker", session_maker)


async def _create(client, headers, items, **extra):
    response = await client.post(
        "/api/v1/outfits/studio",
        json={"items": items, "occasion": "casual", **extra},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _edit(client, headers, outfit_id, **payload):
    response = await client.patch(f"/api/v1/outfits/{outfit_id}", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def _read(client, db_session, headers, outfit_id):
    db_session.expire_all()  # the job wrote in its own session
    return (await client.get(f"/api/v1/outfits/{outfit_id}", headers=headers)).json()


@pytest.mark.asyncio
@pytest.mark.usefixtures("background")
class TestSelfMadeLook:
    async def test_empty_name_gets_name_and_text(self, client, auth_headers, db_session, items):
        with patch(GENERATE, AsyncMock(return_value=_text("Crisp weekend whites"))):
            created = await _create(client, auth_headers, items, name="  ")
            assert created["name"] is None
            assert created["summary_writing"] is True
            await _finish()
        got = await _read(client, db_session, auth_headers, created["id"])
        assert got["name"] == "Crisp weekend whites"
        assert got["reasoning"] == "Crisp weekend whites"
        assert got["highlights"] == ["Calm colors."]
        assert got["style_notes"] == "Tuck it in."
        assert got["summary_stale"] is False
        assert got["summary_writing"] is False

    async def test_typed_name_stays_and_text_is_written(
        self, client, auth_headers, db_session, items
    ):
        with patch(GENERATE, AsyncMock(return_value=_text("Crisp weekend whites"))):
            created = await _create(client, auth_headers, items, name="Date night")
            await _finish()
        got = await _read(client, db_session, auth_headers, created["id"])
        assert got["name"] == "Date night"
        assert got["reasoning"] == "Crisp weekend whites"

    async def test_edit_rewrites_text_and_generated_name(
        self, client, auth_headers, db_session, items
    ):
        with patch(GENERATE, AsyncMock(side_effect=[_text("First"), _text("Second")])):
            created = await _create(client, auth_headers, items)
            await _finish()
            db_session.expire_all()
            # The editor sends the name it shows back unchanged.
            await _edit(client, auth_headers, created["id"], name="First", items=items[:2])
            await _finish()
        got = await _read(client, db_session, auth_headers, created["id"])
        assert (got["name"], got["reasoning"]) == ("Second", "Second")

    async def test_new_occasion_is_saved_and_rewrites_the_text(
        self, client, auth_headers, db_session, items
    ):
        ai = AsyncMock(side_effect=[_text("First"), _text("Second")])
        with patch(GENERATE, ai):
            created = await _create(client, auth_headers, items, name="Mine")
            await _finish()
            db_session.expire_all()
            await _edit(client, auth_headers, created["id"], name="Mine", occasion="office")
            await _finish()
        got = await _read(client, db_session, auth_headers, created["id"])
        assert (got["name"], got["occasion"], got["reasoning"]) == ("Mine", "office", "Second")
        assert "Occasion: office" in ai.call_args.args[0]

    async def test_rename_alone_does_not_ask_the_ai_and_clearing_uses_the_headline(
        self, client, auth_headers, db_session, items
    ):
        ai = AsyncMock(return_value=_text("First"))
        with patch(GENERATE, ai):
            created = await _create(client, auth_headers, items)
            await _finish()
            db_session.expire_all()
            renamed = await _edit(client, auth_headers, created["id"], name="Mine")
            cleared = await _edit(client, auth_headers, created["id"], name="", items=items)
        assert renamed["name"] == "Mine"
        assert cleared["name"] == "First"
        assert ai.await_count == 1

    async def test_edit_while_the_ai_writes_gets_another_round(
        self, client, auth_headers, db_session, items
    ):
        first_asked, go_on = asyncio.Event(), asyncio.Event()
        prompts = []

        async def answer(prompt, **_):
            prompts.append(prompt)
            if len(prompts) == 1:
                first_asked.set()
                await go_on.wait()
                return _text("First")
            return _text("Second")

        with patch(GENERATE, side_effect=answer):
            created = await _create(client, auth_headers, items)
            await asyncio.wait_for(first_asked.wait(), 5)
            await _edit(client, auth_headers, created["id"], name="Typed", items=items[:2])
            go_on.set()
            await _finish()
        got = await _read(client, db_session, auth_headers, created["id"])
        assert (got["name"], got["reasoning"]) == ("Typed", "Second")
        assert "sneakers" in prompts[0] and "sneakers" not in prompts[1]

    async def test_failure_keeps_the_look_and_opening_it_tries_again(
        self, client, auth_headers, db_session, items
    ):
        with patch(GENERATE, AsyncMock(side_effect=RuntimeError("down"))):
            created = await _create(client, auth_headers, items)
            await _finish()
        got = await _read(client, db_session, auth_headers, created["id"])
        assert got["summary_stale"] is True and got["summary_writing"] is False
        with patch(GENERATE, AsyncMock(return_value=_text("Later"))):
            response = await client.post(
                f"/api/v1/outfits/{created['id']}/refresh-summary", headers=auth_headers
            )
        assert response.json()["name"] == "Later"

    async def test_opening_while_it_writes_waits_instead_of_asking_twice(
        self, client, auth_headers, db_session, items
    ):
        ai = AsyncMock(return_value=_text("Once"))
        with patch(GENERATE, ai):
            created = await _create(client, auth_headers, items)
            db_session.expire_all()
            response = await client.post(
                f"/api/v1/outfits/{created['id']}/refresh-summary", headers=auth_headers
            )
        assert response.json()["name"] == "Once"
        assert ai.await_count == 1

    async def test_without_ai_the_look_is_saved_plain(
        self, client, auth_headers, items, monkeypatch
    ):
        monkeypatch.setattr(get_settings(), "ai_text_enabled", False)
        created = await _create(client, auth_headers, items)
        assert created["summary_stale"] is False
        assert created["summary_writing"] is False


async def _finish():
    for outfit_id in list(svc._running):
        await svc.wait_until_written(outfit_id)


@pytest.mark.parametrize(
    ("name", "old", "expected"),
    [
        (None, None, "New"),
        ("", "Old", "New"),
        ("Old", "Old", "New"),
        ("Casual · Old", "Old", "Casual · New"),
        ("カジュアル・Old", "Old", "カジュアル・New"),
        ("My Old", "Old", "My Old"),
        ("Kompliment 3", "Old", "Kompliment 3"),
        ("Typed", None, "Typed"),
    ],
)
def test_name_for_headline(name, old, expected):
    assert name_for_headline(name, old, "New") == expected

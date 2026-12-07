"""Ask AI: chat with the app's context, and inspo pictures that are never stored."""

import base64
import json
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import assistant as assistant_api
from app.config import get_settings
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.plan import OutfitPlan
from app.models.tryon import TryOn, TryOnProfile
from app.models.user import User
from app.services import assistant_service as svc
from app.services import tryon_service as tryon
from app.services.ai_service import AIService, TextGenerationResult
from app.services.image_service import ImageService
from app.utils.timezone import get_user_today


def _jpeg(size=(400, 600), color=(10, 200, 30)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _clean_jobs():
    svc._jobs.clear()
    yield
    svc._jobs.clear()


@pytest.fixture
def maker(monkeypatch, session_maker):
    monkeypatch.setattr(assistant_api, "session_maker", session_maker)
    return session_maker


@pytest.fixture
def enabled(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_tryon_model", "image/model-a")
    monkeypatch.setattr(settings, "ai_base_url", "https://ai.example/api/v1")
    monkeypatch.setattr(settings, "ai_internal_enabled", True)
    return settings


@pytest.fixture
def ai_answer(monkeypatch):
    """Replaces the text model; set calls['reply'] to what it answers."""
    calls = {"reply": "{}", "seen": []}

    async def generate_text(self, prompt, system_prompt=None, return_metadata=False, history=None):
        calls["seen"].append({"prompt": prompt, "system": system_prompt, "history": history})
        return TextGenerationResult(content=calls["reply"], model="text/model", endpoint="default")

    monkeypatch.setattr(AIService, "generate_text", generate_text)
    return calls


@pytest.fixture
def fake_image(monkeypatch):
    calls = []

    async def generate(person, garments, category, prompt=None):
        calls.append(
            {"person": person, "garments": garments, "category": category, "prompt": prompt}
        )
        return _jpeg((10, 10), (200, 10, 10)), "image/model-a"

    monkeypatch.setattr(tryon, "generate_image", generate)
    return calls


async def _item(db: AsyncSession, user: User, type_: str, color: str, **extra) -> ClothingItem:
    paths = await ImageService().process_and_store(user.id, _jpeg(), "item.jpg")
    item = ClothingItem(
        user_id=user.id,
        type=type_,
        primary_color=color,
        image_path=paths["image_path"],
        medium_path=paths["medium_path"],
        thumbnail_path=paths["thumbnail_path"],
        status=ItemStatus.ready,
        **extra,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def _outfit(db, user, items, **extra) -> Outfit:
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        status=extra.pop("status", OutfitStatus.accepted),
        source=OutfitSource.manual,
        **extra,
    )
    db.add(outfit)
    await db.flush()
    for n, item in enumerate(items):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=n))
    await db.commit()
    return outfit


@pytest.fixture
async def wardrobe(db_session, test_user):
    jeans = await _item(db_session, test_user, "jeans", "blue", name="Lieblingsjeans")
    tee = await _item(db_session, test_user, "top", "white")
    jacket = await _item(db_session, test_user, "jacket", "black")
    shoes = await _item(db_session, test_user, "sneakers", "white")
    look = await _outfit(db_session, test_user, [jeans, tee, jacket, shoes], name="Stadtbummel")
    return {"jeans": jeans, "tee": tee, "jacket": jacket, "shoes": shoes, "look": look}


async def _finish(client: AsyncClient, headers, job_id: str) -> dict:
    job = svc._jobs[job_id]
    await job.task
    response = await client.get(f"/api/v1/assistant/jobs/{job_id}", headers=headers)
    assert response.status_code == 200
    return response.json()


async def _profile_photo(db, user) -> Path:
    relative = tryon.store_upload(user.id, _jpeg((600, 900)), "me.jpg", "profile")
    db.add(TryOnProfile(user_id=user.id, photo_path=relative, category="full_body"))
    await db.commit()
    return tryon.absolute(relative)


# --------------------------------------------------------------------------- context


async def test_context_has_pieces_looks_days_and_dislikes(db_session, test_user, wardrobe):
    today = get_user_today(test_user)
    planned = await _outfit(
        db_session,
        test_user,
        [wardrobe["jeans"], wardrobe["tee"]],
        scheduled_for=today + timedelta(days=2),
    )
    db_session.add(
        OutfitPlan(user_id=test_user.id, day=today + timedelta(days=2), outfit_id=planned.id)
    )
    worn = await _outfit(
        db_session,
        test_user,
        [wardrobe["jeans"], wardrobe["jacket"]],
        scheduled_for=today - timedelta(days=3),
    )
    db_session.add(
        UserFeedback(outfit_id=worn.id, worn_at=today - timedelta(days=3), actually_worn=True)
    )
    await _outfit(
        db_session, test_user, [wardrobe["tee"], wardrobe["shoes"]], status=OutfitStatus.rejected
    )
    await db_session.commit()

    context = await svc.build_context(db_session, test_user)

    assert '"Lieblingsjeans" jeans' in context.text
    assert "Pieces per main colour" in context.text and "white 2" in context.text
    assert '"Stadtbummel"' in context.text
    assert (
        "PLANNED DAYS" in context.text and (today + timedelta(days=2)).isoformat() in context.text
    )
    assert "WORN DAYS" in context.text and (today - timedelta(days=3)).isoformat() in context.text
    assert "DISLIKED" in context.text
    # The rejected outfit is not a saved look.
    assert context.text.count("O") and len(context.outfits) == 3
    assert "colour type: not set" in context.text


async def test_colour_type_is_used_when_set(db_session, test_user_with_preferences):
    from app.models.preference import UserPreference

    prefs = await db_session.scalar(
        select(UserPreference).where(UserPreference.user_id == test_user_with_preferences.id)
    )
    prefs.occasion_preferences = {"color_season": "deep-autumn", "about_me": "No polyester."}
    await db_session.commit()
    context = await svc.build_context(db_session, test_user_with_preferences)
    assert "Colour type (seasonal colour analysis): Deep Autumn" in context.text
    assert "not a rule" in context.text
    assert '"No polyester."' in context.text
    assert "Personal colour type: not set" not in context.text


# --------------------------------------------------------------------------- chat


async def test_context_knows_compliments_and_thumbs_up(db_session, test_user, wardrobe):
    """Ask AI sees the same feedback the suggestions learn from (Michael, 2026-12-07)."""
    from app.models.plan import DayReaction, ItemCompliment

    today = get_user_today(test_user)
    worn = await _outfit(
        db_session,
        test_user,
        [wardrobe["jeans"], wardrobe["tee"]],
        scheduled_for=today - timedelta(days=1),
    )
    db_session.add(
        UserFeedback(outfit_id=worn.id, worn_at=today - timedelta(days=1), actually_worn=True)
    )
    db_session.add(DayReaction(user_id=test_user.id, day=today - timedelta(days=1), liked=True))
    batch = uuid4()
    for _ in range(2):
        db_session.add(
            ItemCompliment(
                user_id=test_user.id,
                item_id=wardrobe["jeans"].id,
                day=today - timedelta(days=1),
                batch_id=uuid4(),
            )
        )
    db_session.add(
        ItemCompliment(user_id=test_user.id, item_id=wardrobe["tee"].id, day=today, batch_id=batch)
    )
    await db_session.commit()

    context = await svc.build_context(db_session, test_user)

    jeans_line = next(line for line in context.text.splitlines() if "Lieblingsjeans" in line)
    assert "complimented 2x" in jeans_line
    assert "complimented 1x" in context.text
    worn_line = next(
        line
        for line in context.text.splitlines()
        if (today - timedelta(days=1)).isoformat() in line
    )
    assert "thumbs up" in worn_line


async def test_chat_answers_with_a_picture_plan(
    client, auth_headers, wardrobe, maker, ai_answer, enabled
):
    ai_answer["reply"] = (
        "```json\n"
        + json.dumps(
            {
                "answer": "Orange fehlt dir. Soll ich ein Inspo-Bild machen?",
                "inspo": {
                    "title": "Orange Akzent",
                    "base_outfit": "O1",
                    "keep_items": [1, 3, 4, 99],
                    "new_pieces": [
                        {"type": "jacket", "description": "burnt orange leather biker jacket"},
                        {"type": "spaceship", "description": "nope"},
                    ],
                },
                "make_inspo_now": False,
            }
        )
        + "\n```"
    )
    response = await client.post(
        "/api/v1/assistant/chat",
        json={
            "message": "Welche Farbe fehlt mir?",
            "history": [
                {"role": "user", "content": "Hallo"},
                {
                    "role": "assistant",
                    "content": "Hi!",
                    "inspo": {
                        "keep_item_ids": [str(wardrobe["jeans"].id)],
                        "new_pieces": [{"type": "scarf", "description": "red scarf"}],
                    },
                },
            ],
        },
        headers=auth_headers,
    )
    assert response.status_code == 202
    job = await _finish(client, auth_headers, response.json()["id"])

    assert job["status"] == "done"
    result = job["result"]
    assert result["answer"].startswith("Orange fehlt dir")
    inspo = result["inspo"]
    assert inspo["title"] == "Orange Akzent"
    assert inspo["base_outfit_id"] == str(wardrobe["look"].id)
    assert inspo["base_outfit_name"] == "Stadtbummel"
    assert inspo["new_pieces"] == [
        {"type": "jacket", "description": "burnt orange leather biker jacket"}
    ]
    # Unknown numbers are dropped; the rest are the user's own pieces.
    assert len(inspo["keep_items"]) == 3
    assert result["make_inspo_now"] is False

    seen = ai_answer["seen"][0]
    assert seen["prompt"] == "Welche Farbe fehlt mir?"
    assert "German" in seen["system"] and "WARDROBE" in seen["system"]
    replay = json.loads(seen["history"][1]["content"])
    assert replay["answer"] == "Hi!"
    assert replay["inspo"]["new_pieces"] == [{"type": "scarf", "description": "red scarf"}]
    assert replay["inspo"]["keep_items"]  # turned back into a number

    # Handed out once, then forgotten: nothing of the chat stays on the server.
    again = await client.get(f"/api/v1/assistant/jobs/{job['id']}", headers=auth_headers)
    assert again.status_code == 404


async def test_plain_text_answer_is_shown_without_picture(
    client, auth_headers, maker, ai_answer, enabled
):
    ai_answer["reply"] = "Einfach nur Text."
    response = await client.post(
        "/api/v1/assistant/chat", json={"message": "Hi"}, headers=auth_headers
    )
    job = await _finish(client, auth_headers, response.json()["id"])
    assert job["result"] == {"answer": "Einfach nur Text.", "inspo": None, "make_inspo_now": False}


async def test_ai_failure_has_its_code(client, auth_headers, maker, monkeypatch, enabled):
    import httpx

    async def fail(self, *args, **kwargs):
        request = httpx.Request("POST", "https://ai.example")
        raise httpx.HTTPStatusError(
            "no credit", request=request, response=httpx.Response(402, request=request)
        )

    monkeypatch.setattr(AIService, "generate_text", fail)
    response = await client.post(
        "/api/v1/assistant/chat", json={"message": "Hi"}, headers=auth_headers
    )
    job = await _finish(client, auth_headers, response.json()["id"])
    assert job["status"] == "failed"
    assert job["error_code"] == "AI_CREDIT_EXHAUSTED"


async def test_jobs_belong_to_their_user(client, auth_headers, maker, ai_answer, enabled):
    response = await client.post(
        "/api/v1/assistant/chat", json={"message": "Hi"}, headers=auth_headers
    )
    job = svc._jobs[response.json()["id"]]
    await job.task
    assert svc.get_job(uuid4(), job.id) is None


# --------------------------------------------------------------------------- inspo pictures


async def test_inspo_needs_a_photo(client, auth_headers, wardrobe, enabled):
    response = await client.post(
        "/api/v1/assistant/inspo",
        json={"new_pieces": [{"type": "jacket", "description": "orange leather jacket"}]},
        headers=auth_headers,
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "TRYON_PERSON_PHOTO_REQUIRED"


async def test_inspo_swaps_the_jacket_and_stores_nothing(
    client, auth_headers, db_session, test_user, wardrobe, enabled, fake_image
):
    await _profile_photo(db_session, test_user)
    folder = tryon.user_dir(test_user.id)
    files_before = sorted(folder.iterdir())

    response = await client.post(
        "/api/v1/assistant/inspo",
        json={
            "keep_item_ids": [str(wardrobe[k].id) for k in ("jeans", "tee", "jacket", "shoes")],
            "new_pieces": [{"type": "jacket", "description": "orange leather biker jacket"}],
            "include_extras": False,
        },
        headers=auth_headers,
    )
    assert response.status_code == 202, response.text
    job = await _finish(client, auth_headers, response.json()["id"])

    assert job["status"] == "done"
    assert job["result"]["image"].startswith("data:image/jpeg;base64,")
    base64.b64decode(job["result"]["image"].split(",", 1)[1])
    call = fake_image[0]
    labels = [g.label for g in call["garments"]]
    # Owned jacket replaced by the new one; sneakers skipped with the switch off.
    assert len(call["garments"]) == 3
    assert labels[-1] == "orange leather biker jacket (jacket)"
    assert call["garments"][-1].path is None
    assert all("black jacket" not in label for label in labels)
    assert "NEW piece" in call["prompt"] and "image 3" in call["prompt"]
    assert call["category"] == "full_body"

    assert sorted(folder.iterdir()) == files_before
    assert (
        await db_session.scalar(
            select(func.count()).select_from(TryOn).where(TryOn.user_id == test_user.id)
        )
        == 0
    )
    config = await client.get("/api/v1/assistant/inspo/config", headers=auth_headers)
    assert config.json() == {"enabled": True, "has_photo": True}


async def test_inspo_with_extras_dresses_shoes(
    client, auth_headers, db_session, test_user, wardrobe, enabled, fake_image
):
    await _profile_photo(db_session, test_user)
    response = await client.post(
        "/api/v1/assistant/inspo",
        json={
            "keep_item_ids": [str(wardrobe[k].id) for k in ("jeans", "tee", "shoes")],
            "new_pieces": [{"type": "jacket", "description": "orange leather jacket"}],
            "include_extras": True,
        },
        headers=auth_headers,
    )
    await _finish(client, auth_headers, response.json()["id"])
    assert len(fake_image[0]["garments"]) == 4


async def test_new_shoes_need_the_switch(
    client, auth_headers, db_session, test_user, wardrobe, enabled, fake_image
):
    await _profile_photo(db_session, test_user)
    response = await client.post(
        "/api/v1/assistant/inspo",
        json={"new_pieces": [{"type": "sneakers", "description": "orange sneakers"}]},
        headers=auth_headers,
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "INSPO_NEW_PIECE_SKIPPED"


async def test_inspo_has_no_daily_limit(
    client, auth_headers, db_session, test_user, wardrobe, enabled, fake_image
):
    """Michael removed the daily try-on limit (2026-12-07): many inspo pictures in a row work."""
    await _profile_photo(db_session, test_user)
    for _ in range(25):
        response = await client.post(
            "/api/v1/assistant/inspo",
            json={"new_pieces": [{"type": "jacket", "description": "orange jacket"}]},
            headers=auth_headers,
        )
        assert response.status_code == 202, response.text
        await _finish(client, auth_headers, response.json()["id"])


async def test_other_users_pieces_are_ignored(
    client, auth_headers, db_session, test_user, enabled, fake_image
):
    await _profile_photo(db_session, test_user)
    response = await client.post(
        "/api/v1/assistant/inspo",
        json={
            "keep_item_ids": ["00000000-0000-0000-0000-000000000001"],
            "new_pieces": [{"type": "dress", "description": "orange silk dress"}],
        },
        headers=auth_headers,
    )
    await _finish(client, auth_headers, response.json()["id"])
    assert [g.path for g in fake_image[0]["garments"]] == [None]


def test_inspo_prompt_numbers_only_photographed_pieces():
    garments = [
        tryon.GarmentInput(Path("/a.jpg"), "blue jeans", "bottom"),
        tryon.GarmentInput(None, "orange leather jacket (jacket)", "outer_layer"),
        tryon.GarmentInput(Path("/b.jpg"), "white t-shirt", "base_top"),
    ]
    prompt = tryon.build_inspo_prompt("full_body", garments)
    assert "blue jeans: exactly the garment in image 2" in prompt
    assert "white t-shirt: exactly the garment in image 3" in prompt
    assert "orange leather jacket (jacket): a NEW piece" in prompt


async def test_outfit_choices_list_each_outfit_once(
    client, auth_headers, db_session, test_user, wardrobe
):
    today = get_user_today(test_user)
    # Same pieces as the saved look: shown once.
    await _outfit(
        db_session,
        test_user,
        [wardrobe["jeans"], wardrobe["tee"], wardrobe["jacket"], wardrobe["shoes"]],
    )
    planned = await _outfit(
        db_session, test_user, [wardrobe["jeans"], wardrobe["tee"]], scheduled_for=today
    )
    db_session.add(OutfitPlan(user_id=test_user.id, day=today, outfit_id=planned.id))
    await _outfit(db_session, test_user, [wardrobe["tee"]], status=OutfitStatus.rejected)
    await db_session.commit()

    response = await client.get("/api/v1/assistant/inspo/outfits", headers=auth_headers)
    assert response.status_code == 200
    outfits = response.json()["outfits"]
    assert [o["kind"] for o in outfits] == ["lookbook", "planned"]
    assert outfits[1]["day"] == today.isoformat()
    assert {i["id"] for i in outfits[0]["items"]} == {
        str(wardrobe[k].id) for k in ("jeans", "tee", "jacket", "shoes")
    }
    assert all(i["thumbnail_url"] for i in outfits[0]["items"])


async def test_a_new_dress_replaces_top_and_bottom(
    client, auth_headers, db_session, test_user, wardrobe, enabled, fake_image
):
    await _profile_photo(db_session, test_user)
    response = await client.post(
        "/api/v1/assistant/inspo",
        json={
            "keep_item_ids": [str(wardrobe[k].id) for k in ("jeans", "tee", "jacket")],
            "new_pieces": [{"type": "dress", "description": "orange silk midi dress"}],
        },
        headers=auth_headers,
    )
    await _finish(client, auth_headers, response.json()["id"])
    labels = [g.label for g in fake_image[0]["garments"]]
    assert labels == ["orange silk midi dress (dress)", "black jacket"]


def test_replaced_roles():
    assert svc.replaced_roles(["outer_layer"]) == {"outer_layer"}
    assert svc.replaced_roles(["accessory"]) == set()
    assert {"bottom", "base_top"} <= svc.replaced_roles(["full_body"])

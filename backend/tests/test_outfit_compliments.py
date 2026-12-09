"""A whole-outfit compliment counts for the outfit too (Michael, 2026-12-09).

Every piece gets +1 (as before) and the outfit's counter +1. The outfit lands in the lookbook:
an existing entry with the same pieces keeps its name; otherwise a new entry "Kompliment N"
is made, N counting up. Complimenting it again only raises its counter. Undo takes it back.
"""

from sqlalchemy import func, select, update

from app.models.outfit import Outfit
from app.models.user import User
from tests import test_plans
from tests.test_day_reactions import _compliment, _complimented
from tests.test_plans import API, TODAY, _item, _look, _plan
from tests.wear_days_helpers import add_worn_day

clock = test_plans.clock


async def _german(db, user):
    await db.execute(update(User).where(User.id == user.id).values(locale="de"))
    await db.commit()


async def _outfit_cards(client, headers, **params) -> list[dict]:
    r = await client.get(
        f"{API}/outfits", headers=headers, params={"group": "outfit", "page_size": 50, **params}
    )
    assert r.status_code == 200, r.text
    return r.json()["outfits"]


async def _lookbook(client, headers) -> list[dict]:
    return await _outfit_cards(client, headers, is_lookbook=True)


async def _worn_today(db, user, kinds):
    items = [await _item(db, user, kind) for kind in kinds]
    await add_worn_day(db, user, items, TODAY)
    await db.commit()
    db.expunge_all()
    return items


class TestOutfitCounter:
    async def test_a_lookbook_look_keeps_its_name_and_counts_up(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user, name="Büro")
        await _plan(client, auth_headers, look.id, TODAY)
        assert (await _compliment(client, auth_headers, TODAY)).status_code == 200
        await _compliment(client, auth_headers, TODAY)

        cards = await _lookbook(client, auth_headers)
        assert len(cards) == 1
        assert cards[0]["name"] == "Büro"
        assert cards[0]["group"]["compliment_count"] == 2
        for item in items:
            assert await _complimented(client, auth_headers, item.id) == 2

    async def test_a_new_look_goes_into_the_lookbook_as_kompliment_n(
        self, client, db_session, test_user, auth_headers, clock
    ):
        await _german(db_session, test_user)
        await _worn_today(db_session, test_user, ["shirt", "jeans"])
        assert await _lookbook(client, auth_headers) == []

        await _compliment(client, auth_headers, TODAY)
        await _compliment(client, auth_headers, TODAY)
        cards = await _lookbook(client, auth_headers)
        assert [c["name"] for c in cards] == ["Kompliment 1"]
        assert cards[0]["group"]["compliment_count"] == 2
        assert "lookbook" in cards[0]["group"]["tags"] and "worn" in cards[0]["group"]["tags"]

        # Another outfit today (logged instead): the next number.
        others = [await _item(db_session, test_user, k) for k in ("dress", "boots")]
        r = await client.post(
            f"{API}/wear-check/log",
            headers=auth_headers,
            json={
                "worn_on": TODAY.isoformat(),
                "items": [str(i.id) for i in others],
                "replace": True,
            },
        )
        assert r.status_code == 201, r.text
        await _compliment(client, auth_headers, TODAY)
        names = sorted(c["name"] for c in await _lookbook(client, auth_headers))
        assert names == ["Kompliment 1", "Kompliment 2"]

    async def test_a_piece_compliment_does_not_count_for_the_outfit(
        self, client, db_session, test_user, auth_headers, clock
    ):
        items = await _worn_today(db_session, test_user, ["shirt", "jeans"])
        await _compliment(client, auth_headers, TODAY, items[0].id)
        assert await _lookbook(client, auth_headers) == []
        cards = await _outfit_cards(client, auth_headers)
        assert cards[0]["group"]["compliment_count"] == 0

    async def test_undo_takes_the_new_lookbook_entry_out_again(
        self, client, db_session, test_user, auth_headers, clock
    ):
        items = await _worn_today(db_session, test_user, ["shirt", "jeans"])
        await _compliment(client, auth_headers, TODAY)
        assert len(await _lookbook(client, auth_headers)) == 1
        r = await client.delete(
            f"{API}/plans/day/{TODAY.isoformat()}/compliments/last", headers=auth_headers
        )
        assert r.status_code == 200, r.text
        assert await _lookbook(client, auth_headers) == []
        assert await _complimented(client, auth_headers, items[0].id) == 0
        # The worn day itself stays.
        assert (
            await db_session.scalar(
                select(func.count()).select_from(Outfit).where(Outfit.user_id == test_user.id)
            )
            == 1
        )

    async def test_undo_keeps_an_entry_that_was_already_there(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        await _compliment(client, auth_headers, TODAY)
        await client.delete(
            f"{API}/plans/day/{TODAY.isoformat()}/compliments/last", headers=auth_headers
        )
        cards = await _lookbook(client, auth_headers)
        assert len(cards) == 1 and cards[0]["group"]["compliment_count"] == 0

    async def test_complimented_chip_lists_only_complimented_outfits(
        self, client, db_session, test_user, auth_headers, clock
    ):
        await _look(db_session, test_user, name="Never")
        await _worn_today(db_session, test_user, ["shirt", "jeans"])
        await _compliment(client, auth_headers, TODAY)
        cards = await _outfit_cards(client, auth_headers, complimented=True)
        assert len(cards) == 1
        assert cards[0]["group"]["compliment_count"] == 1
        assert cards[0]["name"].endswith(" 1")

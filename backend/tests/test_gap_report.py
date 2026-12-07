"""Gap report: outfit counts per occasion, next piece, missing types and favourite colours."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem, ItemStatus
from app.models.user import User
from app.services import gap_report as gap
from app.services.preference_service import PreferenceService
from tests.test_tryon import _other_user


def _counts(top=0, bottom=0, one_piece=0, shoes=0):
    return {"top": top, "bottom": bottom, "one_piece": one_piece, "shoes": shoes}


class TestRules:
    def test_outfit_is_top_and_bottom_or_one_piece_plus_shoes(self):
        assert gap.outfit_count(_counts(top=3, bottom=2, shoes=1)) == 6
        assert gap.outfit_count(_counts(top=3, bottom=2, one_piece=2, shoes=2)) == 16
        assert gap.outfit_count(_counts(top=3, bottom=2)) == 0  # no shoes, no outfit
        assert gap.outfit_count(_counts(one_piece=1, shoes=1)) == 1

    def test_slots(self):
        assert gap.slot_for("shirt") == "top"
        assert gap.slot_for("hoodie") == "top"  # worn alone
        assert gap.slot_for("cardigan") is None  # a layer
        assert gap.slot_for("jacket") is None
        assert gap.slot_for("jeans") == "bottom"
        assert gap.slot_for("dress") == "one_piece"
        assert gap.slot_for("suit") == "one_piece"
        assert gap.slot_for("sneakers") == "shoes"
        assert gap.slot_for("belt") is None
        assert gap.slot_for(None) is None

    def test_next_piece_adds_the_most_outfits(self):
        # 3 tops, 1 bottom, 1 shoe = 3 outfits. Another bottom adds 3, shoes add 3, a top 1.
        piece, adds = gap.next_piece(_counts(top=3, bottom=1, shoes=1))
        assert piece in ("bottom", "shoes") and adds == 3
        # No shoes: shoes unlock everything.
        assert gap.next_piece(_counts(top=2, bottom=2)) == ("shoes", 4)
        # Empty wardrobe: start with shoes, then the rest.
        assert gap.next_piece(_counts()) == ("shoes", 0)
        assert gap.next_piece(_counts(shoes=1)) == ("one_piece", 1)

    def test_status(self):
        assert gap.status_for(0, 5) == "missing"
        assert gap.status_for(3, 5) == "thin"
        assert gap.status_for(5, 5) == "covered"

    def test_plan_defaults_to_default_occasion_five_days(self):
        assert gap.occasion_plan({}, "casual") == [("casual", 5)]
        chosen = {"gap_report": [{"occasion": "office", "days_per_week": 3}]}
        assert gap.occasion_plan(chosen, "casual") == [("office", 3)]
        invalid = {"gap_report": [{"occasion": "office", "days_per_week": 0}]}
        assert gap.occasion_plan(invalid, "casual") == [("casual", 5)]


async def _add(db: AsyncSession, user: User, type_: str, formality: str | None = "casual", **extra):
    item = ClothingItem(
        user_id=user.id,
        type=type_,
        formality=formality,
        image_path=f"{user.id}/{type_}.jpg",
        status=extra.pop("status", ItemStatus.ready),
        **extra,
    )
    db.add(item)
    await db.commit()
    return item


class TestReport:
    async def test_counts_by_occasion_dress_code(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        for _ in range(3):
            await _add(db_session, test_user, "top")
        await _add(db_session, test_user, "jeans")
        await _add(db_session, test_user, "sneakers")
        await _add(db_session, test_user, "scarf")  # accessories don't count
        await _add(db_session, test_user, "jacket")  # layers don't count
        await _add(db_session, test_user, "shirt", formality="formal")  # not casual
        await _add(db_session, test_user, "pants", status=ItemStatus.processing)  # not ready
        await _add(db_session, test_user, "shorts", is_archived=True, status=ItemStatus.archived)
        other, _ = await _other_user(db_session)
        await _add(db_session, other, "sneakers")

        response = await client.get("/api/v1/gap-report", headers=auth_headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["configured"] is False
        [casual] = body["occasions"]
        assert casual["occasion"] == "casual"
        assert casual["days_per_week"] == 5
        assert casual["counts"] == {"top": 3, "bottom": 1, "one_piece": 0, "shoes": 1}
        assert casual["outfits"] == 3
        assert casual["status"] == "thin"
        assert casual["next_piece"] in ("bottom", "shoes")
        assert casual["next_piece_adds"] == 3
        assert body["ready_items"] == 8

    async def test_covered_occasion_has_no_next_piece(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        for type_ in ("top", "top", "shirt", "jeans", "pants", "sneakers"):
            await _add(db_session, test_user, type_)
        body = (await client.get("/api/v1/gap-report", headers=auth_headers)).json()
        [casual] = body["occasions"]
        assert casual["outfits"] == 6
        assert casual["status"] == "covered"
        assert casual["next_piece"] is None

    async def test_choose_occasions(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        await _add(db_session, test_user, "dress", formality="formal")
        await _add(db_session, test_user, "heels", formality="formal")
        response = await client.put(
            "/api/v1/gap-report/occasions",
            headers=auth_headers,
            json={
                "occasions": [
                    {"occasion": "office", "days_per_week": 5},
                    {"occasion": "date", "days_per_week": 1},
                ]
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["configured"] is True
        by_name = {o["occasion"]: o for o in body["occasions"]}
        assert list(by_name) == ["office", "date"]
        assert by_name["office"]["outfits"] == 1
        assert by_name["office"]["status"] == "thin"
        assert by_name["date"]["status"] == "covered"

        again = (await client.get("/api/v1/gap-report", headers=auth_headers)).json()
        assert [o["occasion"] for o in again["occasions"]] == ["office", "date"]

        # An empty list goes back to the default occasion.
        reset = await client.put(
            "/api/v1/gap-report/occasions", headers=auth_headers, json={"occasions": []}
        )
        assert reset.json()["configured"] is False
        assert len(reset.json()["occasions"]) == 1

    async def test_rejects_bad_occasion_settings(self, client: AsyncClient, auth_headers):
        for occasions in (
            [{"occasion": "moon-landing", "days_per_week": 2}],
            [{"occasion": "casual", "days_per_week": 8}],
            [{"occasion": "casual", "days_per_week": 0}],
            [
                {"occasion": "casual", "days_per_week": 2},
                {"occasion": "casual", "days_per_week": 3},
            ],
        ):
            response = await client.put(
                "/api/v1/gap-report/occasions", headers=auth_headers, json={"occasions": occasions}
            )
            assert response.status_code == 422, occasions

    async def test_missing_types_and_favourite_colours(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        await _add(db_session, test_user, "jeans", primary_color="blue", colors=["blue"])
        await _add(db_session, test_user, "jeans", primary_color="blue", colors=["blue"])
        await _add(db_session, test_user, "shirt", primary_color="white", colors=["white", "red"])
        prefs = await PreferenceService(db_session).get_or_create_preferences(test_user.id)
        prefs.color_favorites = ["blue", "red", "green"]
        await db_session.commit()

        body = (await client.get("/api/v1/gap-report", headers=auth_headers)).json()
        missing = {t["type"]: t["count"] for t in body["missing_types"]}
        assert "jeans" not in missing
        assert missing["shirt"] == 1
        assert "t-shirt" not in missing  # merged into shirt (2026-12)
        assert missing["sneakers"] == 0
        assert body["favorite_colors"] == [
            {"color": "red", "count": 1},
            {"color": "green", "count": 0},
        ]

    async def test_requires_sign_in(self, client: AsyncClient):
        assert (await client.get("/api/v1/gap-report")).status_code == 401

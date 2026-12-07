"""The dashboard's "This week" numbers, the daily AI insights, and the personal settings that
every AI prompt carries (Michael, 2026-12-07)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.insight import DailyInsight, FavoriteMark
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.plan import ItemCompliment, OutfitPlan
from app.models.preference import UserPreference
from app.services import daily_insights, scan_service
from app.services.week_insights import current_week, week_charts, week_days, week_stats
from app.utils.personal_context import (
    color_season_of,
    colour_match,
    personal_prompt_block,
    personal_prompt_lines,
)
from tests.wear_days_helpers import add_worn_day

API = "/api/v1"


async def _item(db, user, type_="shirt", color="navy", **kw) -> ClothingItem:
    item = ClothingItem(
        user_id=user.id,
        type=type_,
        primary_color=color,
        image_path=f"{user.id}/{uuid4().hex}.jpg",
        status=ItemStatus.ready,
        **kw,
    )
    db.add(item)
    await db.flush()
    return item


async def _outfit(db, user, items, *, day=None, source=OutfitSource.manual, **kw) -> Outfit:
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        status=kw.pop("status", OutfitStatus.pending),
        source=source,
        scheduled_for=day,
        **kw,
    )
    db.add(outfit)
    await db.flush()
    for pos, item in enumerate(items):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=pos))
    await db.flush()
    return outfit


# --------------------------------------------------------------------------- This week


class TestWeekStats:
    async def test_empty_week(self, db_session, test_user):
        stats = await week_stats(db_session, test_user)
        assert stats["workdays_planned"] == 0 and stats["workdays_total"] == 5
        assert stats["liked_percent"] is None
        assert stats["compliments"] == stats["favorites"] == 0
        assert stats["new_outfits"] == stats["lookbook_added"] == 0

    async def test_workdays_count_plans_and_worn_days_monday_to_friday_once(
        self, db_session, test_user
    ):
        week = current_week(test_user)
        shirt, jeans = (
            await _item(db_session, test_user),
            await _item(db_session, test_user, "jeans"),
        )
        await add_worn_day(db_session, test_user, [shirt, jeans], week.monday)
        look = await _outfit(db_session, test_user, [shirt, jeans])
        # Tuesday planned, Monday also planned (counts once), Saturday is not a workday,
        # last week's Friday is not this week.
        for day in (
            week.monday,
            week.monday + timedelta(days=1),
            week.monday + timedelta(days=5),
            week.monday - timedelta(days=3),
        ):
            db_session.add(OutfitPlan(user_id=test_user.id, day=day, outfit_id=look.id))
        await db_session.flush()
        assert (await week_stats(db_session, test_user))["workdays_planned"] == 2

    async def test_liked_suggestions_are_the_ones_not_waved_away(self, db_session, test_user):
        week = current_week(test_user)
        a, b = await _item(db_session, test_user), await _item(db_session, test_user, "jeans")
        kept = [
            await _outfit(
                db_session, test_user, [a, b], day=week.today, source=OutfitSource.on_demand
            )
            for _ in range(2)
        ]
        thumbs_down = await _outfit(
            db_session,
            test_user,
            [a],
            day=week.today,
            source=OutfitSource.on_demand,
            status=OutfitStatus.rejected,
        )
        tried_another = await _outfit(
            db_session,
            test_user,
            [b],
            day=week.today,
            source=OutfitSource.on_demand,
            status=OutfitStatus.skipped,
        )
        db_session.add(UserFeedback(outfit_id=tried_another.id, accepted=False))
        # A studio look is no AI suggestion.
        await _outfit(db_session, test_user, [a, b], day=week.today)
        await db_session.flush()
        assert kept and thumbs_down
        stats = await week_stats(db_session, test_user)
        assert stats["suggestions"] == 4
        assert stats["liked_percent"] == 50

    async def test_compliments_favourites_new_outfits_and_lookbook(self, db_session, test_user):
        week = current_week(test_user)
        a = await _item(db_session, test_user, favorite=True)
        db_session.add(FavoriteMark(item_id=a.id, user_id=test_user.id))
        b = await _item(db_session, test_user, "jeans", favorite=True)  # favourite from before
        c = await _item(db_session, test_user, "sneakers")
        # One tap on the whole outfit = one compliment, whatever the number of pieces.
        batch = uuid4()
        for piece in (a, b):
            db_session.add(
                ItemCompliment(
                    user_id=test_user.id, item_id=piece.id, day=week.today, batch_id=batch
                )
            )
        db_session.add(
            ItemCompliment(user_id=test_user.id, item_id=c.id, day=week.today, batch_id=uuid4())
        )
        # A new look saved to the Lookbook, a wear of it (not new), an AI suggestion (new),
        # a disliked suggestion (never counts).
        look = await _outfit(db_session, test_user, [a, b])
        await add_worn_day(db_session, test_user, [a, b], week.today)
        await _outfit(db_session, test_user, [a, c], day=week.today, source=OutfitSource.on_demand)
        await _outfit(
            db_session,
            test_user,
            [b, c],
            day=week.today,
            source=OutfitSource.on_demand,
            status=OutfitStatus.rejected,
        )
        # A look from last week that was saved to the Lookbook again this week is no new outfit,
        # but it is a Lookbook addition.
        old = await _outfit(db_session, test_user, [c])
        old.created_at = datetime.now(UTC) - timedelta(days=30)
        await _outfit(db_session, test_user, [c])
        await db_session.flush()
        assert look

        stats = await week_stats(db_session, test_user)
        assert stats["compliments"] == 2
        assert stats["favorites"] == 1
        assert stats["new_outfits"] == 2
        assert stats["lookbook_added"] == 2

    async def test_endpoint(self, client, auth_headers):
        r = await client.get(f"{API}/analytics/week", headers=auth_headers)
        assert r.status_code == 200, r.text
        assert r.json()["workdays_total"] == 5


async def _favorited_at(db, item_id):
    db.expire_all()
    return await db.scalar(select(FavoriteMark.marked_at).where(FavoriteMark.item_id == item_id))


class TestFavouriteTime:
    async def test_marking_and_unmarking_a_favourite_sets_its_time(
        self, client, db_session, test_user, auth_headers
    ):
        item = await _item(db_session, test_user)
        await db_session.commit()
        item_id = item.id
        r = await client.patch(
            f"{API}/items/{item_id}", headers=auth_headers, json={"favorite": True}
        )
        assert r.status_code == 200, r.text
        assert await _favorited_at(db_session, item_id) is not None
        await db_session.refresh(test_user)
        assert (await week_stats(db_session, test_user))["favorites"] == 1

        await client.patch(f"{API}/items/{item_id}", headers=auth_headers, json={"favorite": False})
        assert await _favorited_at(db_session, item_id) is None


# --------------------------------------------------------------------------- charts


class TestWeekCharts:
    async def test_worn_wins_over_planned_and_each_piece_counts_once_per_day(
        self, db_session, test_user
    ):
        week = current_week(test_user)
        shirt = await _item(db_session, test_user, "shirt", "navy")
        jeans = await _item(db_session, test_user, "jeans", "blue")
        dress = await _item(db_session, test_user, "dress", "red")
        await add_worn_day(db_session, test_user, [shirt, jeans], week.monday)
        other = await _outfit(db_session, test_user, [dress])
        db_session.add(OutfitPlan(user_id=test_user.id, day=week.monday, outfit_id=other.id))
        db_session.add(
            OutfitPlan(
                user_id=test_user.id, day=week.monday + timedelta(days=6), outfit_id=other.id
            )
        )
        await db_session.flush()

        days = await week_days(db_session, test_user)
        assert [(d.day, d.planned) for d in days] == [
            (week.monday, False),
            (week.sunday, True),
        ]
        charts = week_charts(days)
        assert charts["pieces"] == 3 and charts["worn_days"] == 1
        assert {t["key"]: t["count"] for t in charts["types"]} == {
            "shirt": 1,
            "jeans": 1,
            "dress": 1,
        }
        assert {c["key"] for c in charts["colors"]} == {"navy", "blue", "red"}
        assert sum(c["percent"] for c in charts["colors"]) == pytest.approx(100, abs=0.2)


# --------------------------------------------------------------------------- daily insights


AI_ANSWER = """```json
{"style_summary": "Calm navy all week.", "consider": "Bring back the red dress.",
 "insights": [
   {"icon": "palette", "title": "Navy rules", "text": "Your navy shirt came back twice.", "items": [1, 99, "x"]},
   {"icon": "rocket", "title": "", "text": "Something else."},
   {"text": ""}
 ]}
```"""


class TestDailyInsights:
    async def test_answer_is_read_and_numbers_become_pieces(self, db_session, test_user):
        item = await _item(db_session, test_user)
        parsed = daily_insights.parse_insights(AI_ANSWER, {1: item})
        assert parsed["style_summary"] == "Calm navy all week."
        assert len(parsed["insights"]) == 2
        assert parsed["insights"][0]["item_ids"] == [str(item.id)]
        assert parsed["insights"][1]["icon"] == "sparkles"  # unknown icon replaced

    async def test_unreadable_answer_fails_with_a_code(self):
        with pytest.raises(daily_insights.InsightsFailedError) as e:
            daily_insights.parse_insights("sorry", {})
        assert e.value.code == "AI_ANSWER_UNREADABLE"

    async def test_generate_stores_one_set_per_day_with_personal_context(
        self, db_session, test_user_with_preferences
    ):
        user = test_user_with_preferences
        prefs = await db_session.scalar(
            select(UserPreference).where(UserPreference.user_id == user.id)
        )
        prefs.occasion_preferences = {"about_me": "I love knitwear."}
        await _item(db_session, user)
        await db_session.commit()
        prompts = []

        class Result:
            content = AI_ANSWER
            model = "test-model"

        async def fake_generate(self, prompt, system_prompt=None, return_metadata=False, **kw):
            prompts.append((prompt, system_prompt))
            return Result()

        with patch("app.services.ai_service.AIService.generate_text", fake_generate):
            stored = await daily_insights.generate(db_session, user)
            await daily_insights.generate(db_session, user)
        assert stored.content["consider"] == "Bring back the red dress."
        rows = (
            await db_session.scalars(select(DailyInsight).where(DailyInsight.user_id == user.id))
        ).all()
        assert len(rows) == 1
        prompt, system = prompts[0]
        assert "THIS WEEK" in prompt and "Workdays (Mon-Fri)" in prompt
        assert '"I love knitwear."' in system

    async def test_endpoint_starts_once_and_shows_the_stored_text(
        self, client, db_session, test_user, auth_headers
    ):
        started = []
        with patch.object(daily_insights, "start", lambda *a: started.append(a)):
            r = await client.get(f"{API}/analytics/insights/daily", headers=auth_headers)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "generating" and len(started) == 1
        assert r.json()["charts"]["pieces"] == 0

        item = await _item(db_session, test_user)
        db_session.add(
            DailyInsight(
                user_id=test_user.id,
                day=current_week(test_user).today,
                content={
                    "style_summary": "S",
                    "consider": "C",
                    "insights": [
                        {"icon": "heart", "title": "T", "text": "X", "item_ids": [str(item.id)]}
                    ],
                },
            )
        )
        await db_session.commit()
        with patch.object(daily_insights, "start", lambda *a: started.append(a)):
            r = await client.get(f"{API}/analytics/insights/daily", headers=auth_headers)
        body = r.json()
        assert body["status"] == "ready" and not body["stale"] and len(started) == 1
        assert body["insights"][0]["pieces"][0]["id"] == str(item.id)

    async def test_yesterdays_text_shows_while_todays_is_written(
        self, client, db_session, test_user, auth_headers
    ):
        db_session.add(
            DailyInsight(
                user_id=test_user.id,
                day=current_week(test_user).today - timedelta(days=1),
                content={"style_summary": "Old", "consider": "", "insights": []},
            )
        )
        await db_session.commit()
        with patch.object(daily_insights, "start", lambda *a: None):
            body = (
                await client.get(f"{API}/analytics/insights/daily", headers=auth_headers)
            ).json()
        assert body["status"] == "generating" and body["stale"] is True
        assert body["style_summary"] == "Old"


# --------------------------------------------------------------------------- personal settings


class TestPersonalSettings:
    async def test_saved_and_cleared_through_preferences(self, client, auth_headers):
        r = await client.patch(
            f"{API}/users/me/preferences",
            headers=auth_headers,
            json={"color_season": "Soft Autumn", "about_me": "  No polyester, please.  "},
        )
        assert r.status_code == 200, r.text
        assert r.json()["color_season"] == "soft-autumn"
        assert r.json()["about_me"] == "No polyester, please."

        # Another change leaves them alone; null clears them.
        r = await client.patch(
            f"{API}/users/me/preferences", headers=auth_headers, json={"color_avoid": ["red"]}
        )
        assert r.json()["about_me"] == "No polyester, please."
        r = await client.patch(
            f"{API}/users/me/preferences",
            headers=auth_headers,
            json={"color_season": None, "about_me": ""},
        )
        assert r.json()["color_season"] is None and r.json()["about_me"] is None

    async def test_unknown_colour_type_and_too_long_text_are_refused(self, client, auth_headers):
        r = await client.patch(
            f"{API}/users/me/preferences", headers=auth_headers, json={"color_season": "neon"}
        )
        assert r.status_code == 422
        r = await client.patch(
            f"{API}/users/me/preferences", headers=auth_headers, json={"about_me": "x" * 1001}
        )
        assert r.status_code == 422

    def test_prompt_lines(self):
        prefs = UserPreference(
            occasion_preferences={"color_season": "true-winter", "about_me": "Knitwear fan."}
        )
        lines = personal_prompt_lines(prefs)
        assert "True Winter" in lines[0] and "never drop or rank down" in lines[0]
        assert '"Knitwear fan."' in lines[1]
        assert personal_prompt_block(UserPreference(occasion_preferences={})) == ""
        assert personal_prompt_block(prefs).startswith("\n\nABOUT THE USER:")

    def test_suggestion_prompts_carry_them(self):
        from app.services.recommendation_service import RecommendationService

        prefs = UserPreference(
            color_favorites=[],
            color_avoid=[],
            style_profile={},
            occasion_preferences={"color_season": "spring", "about_me": "No wool."},
        )
        text = RecommendationService(None)._format_preferences_for_prompt(prefs, {})
        assert "Colour type (seasonal colour analysis): Spring" in text
        assert '"No wool."' in text

    def test_colour_type_never_weighs_item_scores(self):
        """Information only (Michael, 2026-12-07): the scorer does not read it."""
        import inspect

        from app.services import item_scorer

        assert "color_season" not in inspect.getsource(item_scorer)


# --------------------------------------------------------------------------- Should I buy


def _scan_items(user_id):
    def piece(type_, color):
        return ClothingItem(
            id=uuid4(),
            user_id=user_id,
            type=type_,
            primary_color=color,
            colors=[color],
            formality="casual",
            style=["casual"],
            image_path="x.jpg",
            status=ItemStatus.ready,
        )

    return [
        piece("jeans", "blue"),
        piece("pants", "black"),
        piece("sneakers", "white"),
        piece("boots", "brown"),
        piece("shirt", "white"),
    ]


SCAN = {
    "type": "sweater",
    "primary_color": "orange",
    "colors": ["orange"],
    "formality": "casual",
    "style": ["casual"],
    "pattern": "solid",
}


class TestShouldIBuy:
    def test_colour_type_is_named_but_never_changes_the_verdict(self):
        items = _scan_items(uuid4())
        plan = [("casual", 5)]
        without = scan_service.compare(SCAN, items, plan, [], [])
        autumn = color_season_of(UserPreference(occasion_preferences={"color_season": "autumn"}))
        winter = color_season_of(UserPreference(occasion_preferences={"color_season": "winter"}))
        good = scan_service.compare(SCAN, items, plan, [], [], season=autumn)
        bad = scan_service.compare(SCAN, items, plan, [], [], season=winter)
        assert good["verdict"] == bad["verdict"] == without["verdict"]
        assert {
            "kind": "color_type_flattering",
            "tone": "info",
            "color": "orange",
            "season": "autumn",
        } in good["reasons"]
        assert any(r["kind"] == "color_type_unflattering" for r in bad["reasons"])
        assert not any(r["kind"].startswith("color_type") for r in without["reasons"])

    def test_clash_with_about_me_is_a_hard_point_against(self):
        items = _scan_items(uuid4())
        result = scan_service.compare(
            SCAN,
            items,
            [("casual", 5)],
            [],
            [],
            about_me={"verdict": "conflict", "note": "Looks like polyester, which you avoid."},
        )
        assert result["verdict"] == "skip"
        assert {
            "kind": "about_me_conflict",
            "tone": "con",
            "note": "Looks like polyester, which you avoid.",
        } in result["reasons"]

    def test_colour_match_reads_the_main_colour(self):
        season = color_season_of(UserPreference(occasion_preferences={"color_season": "winter"}))
        assert colour_match(season, ["black", "orange"]) == ("flattering", "black")
        assert colour_match(season, [None, "orange"]) == ("unflattering", "orange")
        assert colour_match(season, ["green"]) == ("neutral", "green")
        assert colour_match(season, []) == ("neutral", None)

    async def test_about_me_check_reads_the_ai_answer(self):
        class Result:
            content = '{"verdict": "conflict", "note": "Polyester."}'

        async def fake(self, prompt, **kw):
            assert "No polyester" in prompt and "German" in prompt
            return Result.content

        with patch("app.services.ai_service.AIService.generate_text", fake):
            got = await scan_service.about_me_check(SCAN, "No polyester", "de", None)
        assert got == {"verdict": "conflict", "note": "Polyester."}

        async def broken(self, prompt, **kw):
            raise RuntimeError("down")

        with patch("app.services.ai_service.AIService.generate_text", broken):
            assert await scan_service.about_me_check(SCAN, "x", "en", None) is None

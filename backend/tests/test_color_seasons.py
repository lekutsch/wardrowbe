from uuid import uuid4

import pytest

from app.models.item import ClothingItem
from app.models.preference import UserPreference
from app.services.item_scorer import _preference_score
from app.services.recommendation_service import RecommendationService
from app.utils.color_seasons import (
    COLOR_SEASONS,
    color_season_adjustment,
    color_season_of,
    validate_color_season,
)
from app.utils.garment_vocabulary import COLORS


def _item(item_type="shirt", primary=None, colors=None) -> ClothingItem:
    return ClothingItem(
        id=uuid4(),
        user_id=uuid4(),
        type=item_type,
        image_path="x.jpg",
        primary_color=primary,
        colors=colors or [],
    )


def _prefs(season=None, **kwargs) -> UserPreference:
    return UserPreference(
        user_id=uuid4(),
        color_favorites=kwargs.get("favorites", []),
        color_avoid=kwargs.get("avoid", []),
        occasion_preferences={"color_season": season} if season else {},
    )


class TestData:
    def test_twelve_types_plus_four_base_seasons(self):
        assert len(COLOR_SEASONS) == 16
        assert {s.family for s in COLOR_SEASONS.values()} == {
            "spring",
            "summer",
            "autumn",
            "winter",
        }

    @pytest.mark.parametrize("season", list(COLOR_SEASONS.values()), ids=lambda s: s.value)
    def test_every_colour_comes_from_the_vocabulary_and_lists_do_not_overlap(self, season):
        assert season.flattering <= set(COLORS)
        assert season.unflattering <= set(COLORS)
        assert not season.flattering & season.unflattering


class TestValidation:
    @pytest.mark.parametrize(
        ("given", "stored"),
        [
            ("true-autumn", "true-autumn"),
            ("True Autumn", "true-autumn"),
            ("deep_winter", "deep-winter"),
            ("", None),
            (None, None),
        ],
    )
    def test_names_are_normalised(self, given, stored):
        assert validate_color_season(given) == stored

    def test_unknown_name_rejected(self):
        with pytest.raises(ValueError):
            validate_color_season("monsoon")

    def test_unknown_stored_value_reads_as_none(self):
        assert color_season_of(_prefs("monsoon")) is None


class TestScoring:
    autumn = COLOR_SEASONS["true-autumn"]

    def test_no_type_changes_nothing(self):
        assert color_season_adjustment(_item(primary="olive"), None) == 0.0
        assert _preference_score(_item(primary="black"), _prefs(), None) == 1.0

    def test_flattering_top_lifted_unflattering_top_lowered(self):
        prefs = _prefs("true-autumn")
        assert _preference_score(_item(primary="olive"), prefs, None) == pytest.approx(1.10)
        assert _preference_score(_item(primary="black"), prefs, None) == pytest.approx(0.88)

    def test_penalty_is_far_softer_than_avoid(self):
        season_only = _preference_score(_item(primary="black"), _prefs("true-autumn"), None)
        avoided = _preference_score(_item(primary="black"), _prefs(avoid=["black"]), None)
        assert avoided < season_only < 1.0

    def test_away_from_face_counts_half(self):
        top = color_season_adjustment(_item("shirt", primary="black"), self.autumn)
        shoes = color_season_adjustment(_item("boots", primary="black"), self.autumn)
        assert shoes == pytest.approx(top / 2)

    def test_scarf_counts_as_near_the_face(self):
        assert color_season_adjustment(
            _item("scarf", primary="olive"), self.autumn
        ) == pytest.approx(0.10)

    def test_secondary_colours_count_softly(self):
        accent = color_season_adjustment(
            _item(primary="navy", colors=["navy", "olive"]), self.autumn
        )
        assert accent == pytest.approx(0.05)
        accent = color_season_adjustment(
            _item(primary="navy", colors=["navy", "pink"]), self.autumn
        )
        assert accent == pytest.approx(-0.04)

    def test_aliases_are_understood(self):
        # "charcoal" is an alias of gray, which does not flatter a True Autumn.
        assert color_season_adjustment(_item(primary="Charcoal"), self.autumn) < 0


class TestPrompt:
    def test_prompt_mentions_type_and_that_it_is_soft(self):
        service = RecommendationService.__new__(RecommendationService)
        text = service._format_preferences_for_prompt(_prefs("soft-summer"))
        assert "Soft Summer" in text
        assert "never drop an otherwise great outfit" in text

    def test_prompt_unchanged_without_type(self):
        service = RecommendationService.__new__(RecommendationService)
        assert "Colour type" not in service._format_preferences_for_prompt(_prefs())

from app.models.item import describe_colors


def test_single_colour_is_just_its_name():
    assert describe_colors("navy", ["navy"]) == "navy"


def test_secondary_colours_follow_the_primary():
    assert describe_colors("navy", ["navy", "white", "red"]) == (
        "navy with white, red (primary color navy)"
    )


def test_primary_falls_back_to_the_first_colour():
    assert describe_colors(None, ["black", "gold"]) == "black with gold (primary color black)"


def test_no_colours():
    assert describe_colors(None, []) is None

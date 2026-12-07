"""T-shirt is no longer a type of its own: it is a shirt (Michael, 2026-12-07).

Covers the vocabulary, every way a type comes in (AI tagging, garment detection, the Ask AI
assistant, item create/edit, filters), Should-I-buy and the migration of stored data.
"""

import importlib.util
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClothingItem, Outfit, PurchaseScan, TryOn, User
from app.models.item import ItemStatus
from app.models.learning import OutfitPerformance
from app.models.outfit import OutfitSource, OutfitStatus
from app.services import gap_report as gap
from app.services import scan_service as svc
from app.services.ai_service import TAGGING_PROMPT, VALID_TYPES, AIService
from app.services.assistant_service import SYSTEM_PROMPT
from app.services.garment_detector import parse_detection
from app.utils.garment_vocabulary import (
    DEFAULT_WASH_INTERVALS,
    ITEM_ROLE,
    SUBTYPES,
    TYPES,
    canonical_type,
    normalize_type,
)
from tests.migration_helpers import migration_downgrade

REVISION = "a8fc64e56e68"
PREVIOUS = "1f6960154ff3"
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def _migration():
    (path,) = (Path(__file__).parent.parent / "migrations" / "versions").glob(f"{REVISION}_*.py")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestVocabulary:
    def test_t_shirt_is_no_type(self):
        assert "t-shirt" not in TYPES
        assert "t-shirt" not in ITEM_ROLE
        assert "t-shirt" not in DEFAULT_WASH_INTERVALS
        assert "t-shirt" not in VALID_TYPES
        assert "t-shirt" not in gap.COMMON_TYPES
        assert "shirt" in gap.COMMON_TYPES

    def test_t_shirt_is_a_shirt_subtype(self):
        assert "t-shirt" in SUBTYPES["shirt"]

    @pytest.mark.parametrize(
        "name", ["t-shirt", "T-Shirt", " t shirt ", "TSHIRT", "tee", "Tee-Shirt"]
    )
    def test_old_names_mean_shirt(self, name):
        assert normalize_type(name) == "shirt"
        assert canonical_type(name) == "shirt"

    def test_other_names_are_left_alone(self):
        assert normalize_type("Jeans") == "jeans"
        assert normalize_type("culottes") is None
        assert canonical_type("unknown") == "unknown"
        assert canonical_type("Culottes") == "Culottes"

    def test_prompts_never_offer_t_shirt_as_a_type(self):
        type_line = TAGGING_PROMPT.split("TYPE (required, pick one):\n")[1].split("\n")[0]
        assert "t-shirt" not in type_line.split(", ")
        assert "T-shirts and tees are shirt" in TAGGING_PROMPT
        types_line = next(line for line in SYSTEM_PROMPT.splitlines() if line.startswith("Types:"))
        assert "t-shirt" not in types_line

    def test_no_translation_names_t_shirt_as_a_type(self):
        import json

        for path in sorted((FRONTEND / "messages").glob("*/constants.json")):
            constants = json.loads(path.read_text())
            assert "t-shirt" not in constants["types"], path
            assert "t-shirt" in constants["subtypes"], path


class TestIncomingTypes:
    def test_ai_tagging_reads_t_shirt_as_shirt(self):
        tags = AIService()._parse_tags_from_response(
            '{"type": "T-Shirt", "primary_color": "white"}'
        )
        assert tags.type == "shirt"
        assert tags.unrecognized_type is None

    def test_garment_detection_reads_tee_as_shirt(self):
        [garment] = parse_detection('[{"type": "tee", "box": [0.1, 0.1, 0.5, 0.5]}]')
        assert garment.type == "shirt"

    async def test_create_and_edit_store_shirt(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        item = ClothingItem(
            user_id=test_user.id, type="jeans", image_path="x.jpg", status=ItemStatus.ready
        )
        db_session.add(item)
        await db_session.commit()

        response = await client.patch(
            f"/api/v1/items/{item.id}", json={"type": "T-Shirt"}, headers=auth_headers
        )
        assert response.status_code == 200, response.text
        assert response.json()["type"] == "shirt"

        listed = await client.get("/api/v1/items?type=t-shirt", headers=auth_headers)
        assert listed.status_code == 200, listed.text
        assert [i["id"] for i in listed.json()["items"]] == [str(item.id)]


def _piece(type_, color="black", **extra) -> ClothingItem:
    from uuid import uuid4

    return ClothingItem(
        id=uuid4(),
        user_id=uuid4(),
        type=type_,
        primary_color=color,
        colors=[color],
        formality="casual",
        image_path="x.jpg",
        status=ItemStatus.ready,
        wear_count=0,
        favorite=False,
        **extra,
    )


class TestShouldIBuy:
    def test_an_old_t_shirt_scan_finds_the_owned_shirt_as_the_same_type(self):
        owned = _piece("shirt", pattern="solid", material="cotton")
        scan = {"type": "t-shirt", "primary_color": "black", "colors": ["black"]}
        scan |= {"pattern": "solid", "material": "cotton", "formality": "casual"}
        assert svc.similarity(scan, owned) == svc.similarity({**scan, "type": "shirt"}, owned)

    def test_shirts_and_former_t_shirts_count_as_one_type_for_gaps(self):
        # Two shirts owned (one was a T-shirt): a new shirt fills no "missing basic" gap.
        items = [
            _piece("shirt", "white"),
            _piece("shirt", "blue", subtype="t-shirt"),
            _piece("jeans", "blue"),
            _piece("sneakers", "white"),
        ]
        scan = {"type": "t-shirt", "primary_color": "green", "colors": ["green"]}
        result = svc.compare(scan, items, [("casual", 5)], [])
        assert not any(g["kind"] == "type" for g in result["gaps"])


class TestMigration:
    def test_retype_reaches_nested_values_only_under_type(self):
        retype = _migration()._retype
        value = {
            "type": "T-Shirt",
            "label": "white t-shirt",
            "gaps": [{"kind": "type", "type": "t-shirt"}],
            "outfits": [{"items": [{"type": "jeans"}, {"type": "tee"}]}],
        }
        fixed, changed = retype(value)
        assert changed
        assert fixed == {
            "type": "shirt",
            "label": "white t-shirt",
            "gaps": [{"kind": "type", "type": "shirt"}],
            "outfits": [{"items": [{"type": "jeans"}, {"type": "shirt"}]}],
        }
        assert retype({"type": "jeans"}) == ({"type": "jeans"}, False)

    @pytest.mark.asyncio
    async def test_moves_stored_t_shirts_to_shirt(self, db_session: AsyncSession, test_user: User):
        user_id = test_user.id
        async with migration_downgrade(db_session, PREVIOUS):
            plain = ClothingItem(user_id=user_id, type="t-shirt", image_path="a.jpg")
            with_subtype = ClothingItem(
                user_id=user_id, type="T-Shirt", subtype="crew-neck", image_path="b.jpg"
            )
            shirt = ClothingItem(
                user_id=user_id, type="shirt", subtype="oxford", image_path="c.jpg"
            )
            jeans = ClothingItem(user_id=user_id, type="jeans", image_path="d.jpg")
            scan = PurchaseScan(
                user_id=user_id,
                status="completed",
                image_path="s.jpg",
                tags={"type": "t-shirt", "primary_color": "white"},
                result={"gaps": [{"kind": "type", "type": "t-shirt", "owned": 1}]},
            )
            try_on = TryOn(
                user_id=user_id,
                status="completed",
                category="upper_body",
                person_image_path="p.jpg",
                garments=[{"type": "t-shirt", "label": "white t-shirt"}, {"type": "jeans"}],
            )
            outfit = Outfit(
                user_id=user_id,
                occasion="casual",
                source=OutfitSource.manual,
                status=OutfitStatus.pending,
            )
            db_session.add_all([plain, with_subtype, shirt, jeans, scan, try_on, outfit])
            await db_session.flush()
            db_session.add(
                OutfitPerformance(
                    outfit_id=outfit.id,
                    user_id=user_id,
                    occasion="casual",
                    item_composition={"top": "t-shirt", "bottom": "jeans"},
                )
            )
            await db_session.commit()
            ids = {n: o.id for n, o in [("plain", plain), ("sub", with_subtype), ("shirt", shirt)]}
            ids |= {"jeans": jeans.id, "scan": scan.id, "try_on": try_on.id, "outfit": outfit.id}

        db_session.expire_all()
        items = {
            i.id: (i.type, i.subtype)
            for i in await db_session.scalars(
                select(ClothingItem).where(ClothingItem.user_id == user_id)
            )
        }
        assert items[ids["plain"]] == ("shirt", "t-shirt")
        assert items[ids["sub"]] == ("shirt", "crew-neck")
        assert items[ids["shirt"]] == ("shirt", "oxford")
        assert items[ids["jeans"]] == ("jeans", None)

        stored_scan = await db_session.get(PurchaseScan, ids["scan"])
        assert stored_scan.tags["type"] == "shirt"
        assert stored_scan.result["gaps"][0]["type"] == "shirt"
        stored_try_on = await db_session.get(TryOn, ids["try_on"])
        assert stored_try_on.garments == [
            {"type": "shirt", "label": "white t-shirt"},
            {"type": "jeans"},
        ]
        composition = (
            await db_session.execute(
                text("SELECT item_composition FROM outfit_performances WHERE outfit_id = :id"),
                {"id": ids["outfit"]},
            )
        ).scalar_one()
        assert composition == {"top": "shirt", "bottom": "jeans"}

        count = (
            await db_session.execute(
                text("SELECT count(*) FROM clothing_items WHERE lower(type) = 't-shirt'")
            )
        ).scalar_one()
        assert count == 0


class TestTryOn:
    @pytest.mark.parametrize(
        ("type_", "subtype", "label"),
        [
            ("shirt", "t-shirt", "white t shirt"),
            ("shirt", "oxford", "white oxford shirt"),
            ("shirt", None, "white shirt"),
            ("dress", "sundress", "white sundress"),
            ("top", " ", "white top"),
        ],
    )
    def test_label_tells_the_image_model_a_t_shirt_is_a_t_shirt(self, type_, subtype, label):
        from app.services.tryon_service import garment_label

        assert garment_label(_piece(type_, "white", subtype=subtype)) == label

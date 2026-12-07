"""Virtual try-on: API, privacy, limits and the image-model call."""

import base64
import json
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import tryon as tryon_api
from app.api.auth import create_access_token
from app.config import get_settings
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.tryon import TryOn, TryOnProfile, TryOnStatus
from app.models.user import User
from app.services import tryon_service as svc
from app.services.image_service import ImageService
from tests.identity_helpers import add_users_with_identities


def _jpeg(size=(600, 900), color=(10, 200, 30)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


RESULT_B64 = base64.b64encode(_jpeg((640, 960), (200, 10, 10))).decode()


@pytest.fixture
def enabled(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_tryon_model", "image/model-a,image/model-b")
    monkeypatch.setattr(settings, "ai_base_url", "https://ai.example/api/v1")
    monkeypatch.setattr(settings, "ai_internal_enabled", True)
    monkeypatch.setattr(settings, "tryon_daily_limit", 20)
    return settings


@pytest.fixture
def started(monkeypatch):
    """Records try-ons the API starts instead of generating them in the background."""
    ids = []
    monkeypatch.setattr(svc, "start", lambda tryon_id, _maker: ids.append(tryon_id))
    return ids


@pytest.fixture
def fake_generate(monkeypatch):
    calls = []

    async def generate(person, garments, category):
        calls.append({"person": person, "garments": garments, "category": category})
        return base64.b64decode(RESULT_B64), "image/model-a"

    monkeypatch.setattr(svc, "generate_image", generate)
    return calls


async def _item(db: AsyncSession, user: User, type_="shirt", **extra) -> ClothingItem:
    paths = await ImageService().process_and_store(user.id, _jpeg((400, 400)), "item.jpg")
    item = ClothingItem(
        user_id=user.id,
        type=type_,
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


async def _outfit(db: AsyncSession, user: User, items: list[ClothingItem]) -> Outfit:
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        status=OutfitStatus.pending,
        source=OutfitSource.manual,
    )
    db.add(outfit)
    await db.flush()
    for n, item in enumerate(items):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=n))
    await db.commit()
    return outfit


async def _other_user(db: AsyncSession, family_id=None) -> tuple[User, dict]:
    uid = uuid4()
    user = User(
        id=uid,
        external_id=f"other-{uid}",
        email=f"other-{uid}@example.com",
        display_name="Other",
        email_verified=True,
        family_id=family_id,
    )
    (identity,) = await add_users_with_identities(db, user)
    await db.commit()
    return user, {"Authorization": f"Bearer {create_access_token(uid, identity.id)}"}


def _files(**photos: bytes) -> dict:
    return {name: (f"{name}.jpg", data, "image/jpeg") for name, data in photos.items()}


class TestConfig:
    async def test_disabled_without_a_model(self, client: AsyncClient, auth_headers, monkeypatch):
        monkeypatch.setattr(get_settings(), "ai_tryon_model", "")
        response = await client.get("/api/v1/try-on/config", headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["enabled"] is False

    async def test_starting_while_disabled_is_refused(
        self, client: AsyncClient, auth_headers, db_session, test_user, monkeypatch
    ):
        monkeypatch.setattr(get_settings(), "ai_tryon_model", "")
        item = await _item(db_session, test_user)
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(item.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 503
        assert response.json()["error_code"] == "TRYON_DISABLED"


class TestSingleGarment:
    async def test_wardrobe_item_try_on_runs_to_completion(
        self,
        client: AsyncClient,
        auth_headers,
        db_session,
        session_maker,
        test_user,
        enabled,
        started,
        fake_generate,
    ):
        item = await _item(db_session, test_user, name="Denim jacket", primary_color="gray")
        item.type = "jacket"
        await db_session.commit()

        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(item.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["status"] == "pending"
        assert body["category"] == "upper_body"
        assert body["garments"][0]["label"] == "gray jacket (Denim jacket)"
        assert started == [svc_uuid(body["id"])]

        await svc.run(started[0], session_maker)

        done = (await client.get(f"/api/v1/try-on/{body['id']}", headers=auth_headers)).json()
        assert done["status"] == "completed", done
        assert done["model"] == "image/model-a"
        assert done["duration_ms"] is not None
        assert fake_generate[0]["category"] == "upper_body"
        assert [g.label for g in fake_generate[0]["garments"]] == ["gray jacket (Denim jacket)"]

        result = await client.get(done["result_image_url"])
        assert result.status_code == 200
        assert result.headers["content-type"] == "image/jpeg"
        original = await client.get(done["person_image_url"])
        assert original.status_code == 200

    async def test_uploaded_garment_photo(
        self, client: AsyncClient, auth_headers, enabled, started
    ):
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"category": "lower_body", "garment_label": "Green skirt"},
            files=_files(person_photo=_jpeg(), garment_photo=_jpeg((300, 300))),
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["category"] == "lower_body"
        assert body["garments"][0]["label"] == "Green skirt"
        assert body["garments"][0]["image_url"].startswith("/api/v1/try-on/files/")

    async def test_needs_exactly_one_garment_source(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        item = await _item(db_session, test_user)
        both = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(item.id)},
            files=_files(person_photo=_jpeg(), garment_photo=_jpeg()),
        )
        assert both.json()["error_code"] == "TRYON_ONE_GARMENT_SOURCE"
        none = await client.post(
            "/api/v1/try-on", headers=auth_headers, files=_files(person_photo=_jpeg())
        )
        assert none.json()["error_code"] == "TRYON_ONE_GARMENT_SOURCE"
        assert started == []

    async def test_needs_a_person_photo(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        item = await _item(db_session, test_user)
        response = await client.post(
            "/api/v1/try-on", headers=auth_headers, data={"item_id": str(item.id)}
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "TRYON_PERSON_PHOTO_REQUIRED"

    async def test_someone_elses_item_is_not_found(
        self, client: AsyncClient, auth_headers, db_session, enabled, started
    ):
        other, _ = await _other_user(db_session)
        item = await _item(db_session, other)
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(item.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 404
        assert started == []

    async def test_not_an_image_is_rejected(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        item = await _item(db_session, test_user)
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(item.id)},
            files={"person_photo": ("me.jpg", b"not an image", "image/jpeg")},
        )
        assert response.status_code == 400
        assert started == []


def svc_uuid(value: str):
    from uuid import UUID

    return UUID(value)


class TestOutfit:
    async def test_outfit_layers_wearables_and_skips_shoes(
        self,
        client: AsyncClient,
        auth_headers,
        db_session,
        session_maker,
        test_user,
        enabled,
        started,
        fake_generate,
    ):
        jacket = await _item(db_session, test_user, "jacket")
        jeans = await _item(db_session, test_user, "jeans")
        shirt = await _item(db_session, test_user, "shirt")
        shoes = await _item(db_session, test_user, "sneakers")
        outfit = await _outfit(db_session, test_user, [jacket, shoes, shirt, jeans])

        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"outfit_id": str(outfit.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["category"] == "full_body"
        assert [g["type"] for g in body["garments"]] == ["jeans", "shirt", "jacket"]
        assert [g["type"] for g in body["skipped"]] == ["sneakers"]
        assert body["outfit_id"] == str(outfit.id)
        assert body["include_extras"] is False

        await svc.run(started[0], session_maker)
        assert [g.label for g in fake_generate[0]["garments"]] == ["jeans", "shirt", "jacket"]

        latest = await client.get(
            "/api/v1/try-on", headers=auth_headers, params={"outfit_id": str(outfit.id)}
        )
        assert latest.json()["total"] == 1
        assert latest.json()["items"][0]["status"] == "completed"

    async def test_outfit_with_nothing_to_wear(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        shoes = await _item(db_session, test_user, "sneakers")
        bag = await _item(db_session, test_user, "bag")
        outfit = await _outfit(db_session, test_user, [shoes, bag])
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"outfit_id": str(outfit.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "TRYON_NOTHING_TO_WEAR"

    async def test_include_extras_dresses_shoes_and_accessories_too(
        self,
        client: AsyncClient,
        auth_headers,
        db_session,
        session_maker,
        test_user,
        enabled,
        started,
        fake_generate,
    ):
        bag = await _item(db_session, test_user, "bag")
        jacket = await _item(db_session, test_user, "jacket")
        jeans = await _item(db_session, test_user, "jeans")
        shoes = await _item(db_session, test_user, "sneakers")
        shirt = await _item(db_session, test_user, "shirt")
        outfit = await _outfit(db_session, test_user, [bag, jacket, jeans, shoes, shirt])

        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"outfit_id": str(outfit.id), "include_extras": "true"},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["category"] == "full_body"
        order = ["jeans", "shirt", "jacket", "sneakers", "bag"]
        assert [g["type"] for g in body["garments"]] == order
        assert body["skipped"] == []
        assert body["include_extras"] is True

        await svc.run(started[0], session_maker)
        garments = fake_generate[0]["garments"]
        assert [g.label for g in garments] == order
        assert svc.build_prompt("full_body", garments).count("shoes on their feet") == 1

    async def test_include_extras_makes_accessory_only_outfit_tryable(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        shoes = await _item(db_session, test_user, "sneakers")
        bag = await _item(db_session, test_user, "bag")
        outfit = await _outfit(db_session, test_user, [shoes, bag])
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"outfit_id": str(outfit.id), "include_extras": "true"},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202, response.text
        assert response.json()["category"] == "full_body"


class TestWardrobePieces:
    """The Try-On tab uses the same shoes-and-accessories switch as an outfit."""

    async def test_picked_pieces_skip_shoes_by_default(
        self,
        client: AsyncClient,
        auth_headers,
        db_session,
        session_maker,
        test_user,
        enabled,
        started,
        fake_generate,
    ):
        shoes = await _item(db_session, test_user, "sneakers")
        shirt = await _item(db_session, test_user, "shirt")
        jeans = await _item(db_session, test_user, "jeans")
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_ids": [str(shoes.id), str(shirt.id), str(jeans.id)]},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["category"] == "full_body"
        assert [g["type"] for g in body["garments"]] == ["jeans", "shirt"]
        assert [g["type"] for g in body["skipped"]] == ["sneakers"]
        assert body["include_extras"] is False
        assert body["outfit_id"] is None

        await svc.run(started[0], session_maker)
        assert [g.label for g in fake_generate[0]["garments"]] == ["jeans", "shirt"]

    async def test_picked_pieces_with_the_switch_dress_shoes_and_accessories(
        self,
        client: AsyncClient,
        auth_headers,
        db_session,
        session_maker,
        test_user,
        enabled,
        started,
        fake_generate,
    ):
        bag = await _item(db_session, test_user, "bag")
        shoes = await _item(db_session, test_user, "sneakers")
        shirt = await _item(db_session, test_user, "shirt")
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={
                "item_ids": [str(bag.id), str(shoes.id), str(shirt.id)],
                "include_extras": "true",
            },
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert [g["type"] for g in body["garments"]] == ["shirt", "sneakers", "bag"]
        assert body["skipped"] == []
        assert body["include_extras"] is True

        await svc.run(started[0], session_maker)
        garments = fake_generate[0]["garments"]
        assert "shoes on their feet" in svc.build_prompt(fake_generate[0]["category"], garments)

        listed = await client.get("/api/v1/try-on", headers=auth_headers)
        assert listed.json()["items"][0]["include_extras"] is True

    async def test_single_shoe_needs_the_switch(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        shoes = await _item(db_session, test_user, "boots")
        off = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(shoes.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert off.status_code == 400
        assert off.json()["error_code"] == "TRYON_NOTHING_TO_WEAR"
        assert started == []

        on = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(shoes.id), "include_extras": "true"},
            files=_files(person_photo=_jpeg()),
        )
        assert on.status_code == 202, on.text
        assert on.json()["category"] == "full_body"
        assert on.json()["include_extras"] is True

    async def test_someone_elses_piece_in_a_selection_is_not_found(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        mine = await _item(db_session, test_user, "shirt")
        other, _ = await _other_user(db_session)
        theirs = await _item(db_session, other, "jeans")
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_ids": [str(mine.id), str(theirs.id)]},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 404
        assert started == []

    async def test_pieces_and_an_outfit_are_two_sources(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        shirt = await _item(db_session, test_user, "shirt")
        outfit = await _outfit(db_session, test_user, [shirt])
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_ids": [str(shirt.id)], "outfit_id": str(outfit.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.json()["error_code"] == "TRYON_ONE_GARMENT_SOURCE"


class TestTryableItems:
    def _items(self, *types):
        return [ClothingItem(id=uuid4(), type=t) for t in types]

    def test_default_skips_extras(self):
        wearable, skipped = svc.tryable_items(self._items("tights", "dress", "boots", "hat"))
        assert [i.type for i in wearable] == ["dress"]
        assert [i.type for i in skipped] == ["tights", "boots", "hat"]

    def test_extras_layer_order(self):
        items = self._items("hat", "blazer", "tie", "shirt", "socks", "pants", "shoes", "tights")
        wearable, skipped = svc.tryable_items(items, include_extras=True)
        assert [i.type for i in wearable] == [
            "tights",
            "socks",
            "pants",
            "shirt",
            "tie",
            "blazer",
            "shoes",
            "hat",
        ]
        assert skipped == []

    def test_cap_drops_accessories_before_clothing(self):
        clothing = ["jeans", "shirt", "cardigan", "jacket"]
        extras = ["watch", "bag", "hat", "scarf", "belt", "accessories", "sneakers", "socks"]
        wearable, skipped = svc.tryable_items(self._items(*extras, *clothing), True)
        assert len(wearable) == svc.MAX_GARMENTS
        assert set(clothing) <= {i.type for i in wearable}
        assert [i.type for i in skipped] == ["sneakers", "socks"]


class TestProfilePhoto:
    async def test_saved_photo_prefills_try_ons_and_old_results_keep_their_copy(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        saved = await client.put(
            "/api/v1/try-on/profile-photo",
            headers=auth_headers,
            data={"category": "full_body"},
            files=_files(photo=_jpeg()),
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["profile_photo_url"]
        assert saved.json()["profile_photo_category"] == "full_body"

        item = await _item(db_session, test_user)
        response = await client.post(
            "/api/v1/try-on", headers=auth_headers, data={"item_id": str(item.id)}
        )
        assert response.status_code == 202, response.text
        tryon = await db_session.get(TryOn, svc_uuid(response.json()["id"]))
        profile = await db_session.get(TryOnProfile, test_user.id)
        assert tryon.person_image_path != profile.photo_path
        assert svc.absolute(tryon.person_image_path).exists()

        profile_file = svc.absolute(profile.photo_path)
        removed = await client.delete("/api/v1/try-on/profile-photo", headers=auth_headers)
        assert removed.status_code == 204
        assert not profile_file.exists()
        assert svc.absolute(tryon.person_image_path).exists()

    async def test_save_as_profile_photo_while_trying_on(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        item = await _item(db_session, test_user)
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(item.id), "save_as_profile_photo": "true"},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202
        config = (await client.get("/api/v1/try-on/config", headers=auth_headers)).json()
        assert config["profile_photo_url"]
        assert config["used_today"] == 1


class TestPrivacy:
    async def test_family_member_cannot_see_try_on_photos(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        from app.models.family import Family

        family = Family(name="Fam", invite_code=uuid4().hex[:12], created_by=test_user.id)
        db_session.add(family)
        await db_session.flush()
        test_user.family_id = family.id
        _, other_headers = await _other_user(db_session, family_id=family.id)
        await db_session.commit()

        item = await _item(db_session, test_user)
        body = (
            await client.post(
                "/api/v1/try-on",
                headers=auth_headers,
                data={"item_id": str(item.id)},
                files=_files(person_photo=_jpeg()),
            )
        ).json()
        unsigned = body["person_image_url"].split("?")[0]

        assert (await client.get(unsigned, headers=auth_headers)).status_code == 200
        assert (await client.get(unsigned, headers=other_headers)).status_code == 401
        assert (await client.get(unsigned)).status_code == 401
        listing = await client.get("/api/v1/try-on", headers=other_headers)
        assert listing.json()["total"] == 0
        detail = await client.get(f"/api/v1/try-on/{body['id']}", headers=other_headers)
        assert detail.status_code == 404

    async def test_a_signature_is_bound_to_its_file(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        item = await _item(db_session, test_user)
        body = (
            await client.post(
                "/api/v1/try-on",
                headers=auth_headers,
                data={"item_id": str(item.id)},
                files=_files(person_photo=_jpeg()),
            )
        ).json()
        path, query = body["person_image_url"].split("?")
        forged = path.rsplit("/", 1)[0] + "/other_file.jpg?" + query
        assert (await client.get(forged)).status_code == 401
        # The /images route, which family members may use, can't reach try-on files.
        tail = path.removeprefix("/api/v1/try-on/files/")
        assert (await client.get(f"/api/v1/images/tryon/{tail}?{query}")).status_code in (
            400,
            401,
            404,
        )


class TestLimits:
    async def test_daily_limit(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        enabled.tryon_daily_limit = 1
        item = await _item(db_session, test_user)
        first = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(item.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert first.status_code == 202
        second = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(item.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert second.status_code == 429
        assert second.json()["error_code"] == "TRYON_DAILY_LIMIT"

    async def test_failed_try_ons_do_not_count(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        enabled.tryon_daily_limit = 1
        db_session.add(
            TryOn(
                user_id=test_user.id,
                status=TryOnStatus.failed,
                category="upper_body",
                person_image_path="tryon/x/y.jpg",
            )
        )
        await db_session.commit()
        item = await _item(db_session, test_user)
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"item_id": str(item.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202

    async def test_at_most_two_running(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        item = await _item(db_session, test_user)
        codes = []
        for _ in range(3):
            r = await client.post(
                "/api/v1/try-on",
                headers=auth_headers,
                data={"item_id": str(item.id)},
                files=_files(person_photo=_jpeg()),
            )
            codes.append(r.status_code)
        assert codes == [202, 202, 429]

    async def test_interrupted_try_ons_expire(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled
    ):
        old = TryOn(
            user_id=test_user.id,
            status=TryOnStatus.processing,
            category="upper_body",
            person_image_path="tryon/x/y.jpg",
            created_at=datetime.now(UTC) - timedelta(hours=2),
        )
        db_session.add(old)
        await db_session.commit()
        body = (await client.get(f"/api/v1/try-on/{old.id}", headers=auth_headers)).json()
        assert body["status"] == "failed"
        assert body["error"]


class TestRunAndDelete:
    async def test_generation_failure_marks_failed(
        self,
        client: AsyncClient,
        auth_headers,
        db_session,
        session_maker,
        test_user,
        enabled,
        started,
        monkeypatch,
    ):
        async def boom(*_):
            raise svc.TryOnGenerationError("image/model-b: content policy")

        monkeypatch.setattr(svc, "generate_image", boom)
        item = await _item(db_session, test_user)
        body = (
            await client.post(
                "/api/v1/try-on",
                headers=auth_headers,
                data={"item_id": str(item.id)},
                files=_files(person_photo=_jpeg()),
            )
        ).json()
        await svc.run(started[0], session_maker)
        done = (await client.get(f"/api/v1/try-on/{body['id']}", headers=auth_headers)).json()
        assert done["status"] == "failed"
        assert "content policy" in done["error"]

    async def test_delete_removes_files(
        self,
        client: AsyncClient,
        auth_headers,
        db_session,
        session_maker,
        test_user,
        enabled,
        started,
        fake_generate,
    ):
        item = await _item(db_session, test_user)
        body = (
            await client.post(
                "/api/v1/try-on",
                headers=auth_headers,
                data={"item_id": str(item.id)},
                files=_files(person_photo=_jpeg()),
            )
        ).json()
        await svc.run(started[0], session_maker)
        async with session_maker() as db:
            row = await db.get(TryOn, svc_uuid(body["id"]))
            files = [svc.absolute(row.person_image_path), svc.absolute(row.result_image_path)]
        assert all(f.exists() for f in files)

        response = await client.delete(f"/api/v1/try-on/{body['id']}", headers=auth_headers)
        assert response.status_code == 204
        assert not any(f.exists() for f in files)
        assert (
            await db_session.scalar(select(TryOn).where(TryOn.id == svc_uuid(body["id"])))
        ) is None

    async def test_deleted_while_generating_leaves_no_file(
        self,
        client: AsyncClient,
        auth_headers,
        db_session,
        session_maker,
        test_user,
        enabled,
        started,
        monkeypatch,
    ):
        item = await _item(db_session, test_user)
        body = (
            await client.post(
                "/api/v1/try-on",
                headers=auth_headers,
                data={"item_id": str(item.id)},
                files=_files(person_photo=_jpeg()),
            )
        ).json()

        async def generate_then_user_deletes(*_):
            await client.delete(f"/api/v1/try-on/{body['id']}", headers=auth_headers)
            await db_session.commit()  # the app's session commits at the end of a request
            return base64.b64decode(RESULT_B64), "image/model-a"

        monkeypatch.setattr(svc, "generate_image", generate_then_user_deletes)
        before = set(svc.user_dir(test_user.id).iterdir())
        await svc.run(started[0], session_maker)
        after = set(svc.user_dir(test_user.id).iterdir())
        assert not [p for p in after - before if p.name.startswith("result_")]


class TestImageModelCall:
    async def test_request_shape_and_fallback_to_the_next_model(
        self, tmp_path, enabled, monkeypatch
    ):
        person = tmp_path / "person.jpg"
        person.write_bytes(_jpeg((600, 900)))
        garment = tmp_path / "garment.jpg"
        garment.write_bytes(_jpeg((300, 300)))
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            requests.append((str(request.url), body, request.headers.get("authorization")))
            if body["model"] == "image/model-a":
                return httpx.Response(400, json={"error": {"message": "unsupported input"}})
            return httpx.Response(200, json={"data": [{"b64_json": RESULT_B64}]})

        real_client = httpx.AsyncClient
        monkeypatch.setattr(
            svc.httpx,
            "AsyncClient",
            lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
        )
        monkeypatch.setattr(enabled, "ai_api_key", "sk-test")

        jpeg, model = await svc.generate_image(
            person, [svc.GarmentInput(garment, "blue shirt")], "upper_body"
        )

        assert model == "image/model-b"
        assert Image.open(BytesIO(jpeg)).format == "JPEG"
        url, body, auth = requests[1]
        assert url == "https://ai.example/api/v1/images"
        assert auth == "Bearer sk-test"
        assert body["aspect_ratio"] == "2:3"
        assert len(body["input_references"]) == 2
        assert body["input_references"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert "blue shirt" in body["prompt"]
        assert "upper-body" in body["prompt"]

    async def test_all_models_failing_raises(self, tmp_path, enabled, monkeypatch):
        person = tmp_path / "person.jpg"
        person.write_bytes(_jpeg())
        real_client = httpx.AsyncClient
        monkeypatch.setattr(
            svc.httpx,
            "AsyncClient",
            lambda **kw: real_client(
                transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"data": []})),
                **kw,
            ),
        )
        with pytest.raises(svc.TryOnGenerationError):
            await svc.generate_image(person, [svc.GarmentInput(person, "x")], "upper_body")

    def test_outfit_prompt_lists_layers(self):
        prompt = svc.build_prompt(
            "full_body",
            [svc.GarmentInput(None, "jeans"), svc.GarmentInput(None, "white shirt")],
        )
        assert "image 2: jeans; image 3: white shirt" in prompt
        assert "images 2 to 3" in prompt
        assert "Replace only their clothing" in prompt
        assert "shoes on their feet" not in prompt

    def test_prompt_with_extras_places_them_and_keeps_framing(self):
        prompt = svc.build_prompt(
            "full_body",
            [
                svc.GarmentInput(None, "jeans", "bottom"),
                svc.GarmentInput(None, "boots", "footwear"),
            ],
        )
        assert "shoes on their feet" in prompt
        assert "leave it out rather than change the framing" in prompt


def test_session_maker_is_the_app_one():
    from app.database import async_session_maker

    assert tryon_api.session_maker is async_session_maker


class TestScannedPiece:
    """ "Should I buy this?" can show the scanned piece on you, with your own pieces."""

    @staticmethod
    async def _scan(db: AsyncSession, user: User, type_="t-shirt", status="completed"):
        from app.models.scan import PurchaseScan
        from app.services import scan_service

        relative = scan_service.store_image(user.id, _jpeg((400, 400), (0, 0, 0)), "shop.jpg")
        scan = PurchaseScan(
            user_id=user.id,
            status=status,
            image_path=relative,
            title="Carhartt long-sleeve",
            tags={"type": type_, "primary_color": "black"} if status == "completed" else None,
        )
        db.add(scan)
        await db.commit()
        return scan

    async def test_scanned_piece_with_owned_pieces(
        self,
        client: AsyncClient,
        auth_headers,
        db_session,
        session_maker,
        test_user,
        enabled,
        started,
        fake_generate,
    ):
        scan = await self._scan(db_session, test_user)
        jeans = await _item(db_session, test_user, "jeans")
        shoes = await _item(db_session, test_user, "sneakers")
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"scan_id": str(scan.id), "item_ids": [str(jeans.id), str(shoes.id)]},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["scan_id"] == str(scan.id)
        assert body["category"] == "full_body"
        assert [g["type"] for g in body["garments"]] == ["jeans", "t-shirt"]
        assert body["garments"][1]["item_id"] is None
        assert body["garments"][1]["image_url"].startswith("/api/v1/try-on/files/")
        assert [g["type"] for g in body["skipped"]] == ["sneakers"]

        await svc.run(started[0], session_maker)
        labels = [g.label for g in fake_generate[0]["garments"]]
        assert labels == ["jeans", "black t shirt (Carhartt long-sleeve)"]

        listed = await client.get(
            "/api/v1/try-on", headers=auth_headers, params={"scan_id": str(scan.id)}
        )
        assert [t["id"] for t in listed.json()["items"]] == [body["id"]]
        other = await client.get(
            "/api/v1/try-on", headers=auth_headers, params={"scan_id": str(uuid4())}
        )
        assert other.json()["items"] == []

    async def test_scanned_shoes_are_dressed_without_the_switch(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        scan = await self._scan(db_session, test_user, "sneakers")
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"scan_id": str(scan.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 202, response.text
        assert [g["type"] for g in response.json()["garments"]] == ["sneakers"]

    async def test_unfinished_or_foreign_scans(
        self, client: AsyncClient, auth_headers, db_session, test_user, enabled, started
    ):
        pending = await self._scan(db_session, test_user, status="pending")
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"scan_id": str(pending.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 409
        other, _ = await _other_user(db_session)
        foreign = await self._scan(db_session, other)
        response = await client.post(
            "/api/v1/try-on",
            headers=auth_headers,
            data={"scan_id": str(foreign.id)},
            files=_files(person_photo=_jpeg()),
        )
        assert response.status_code == 404
        assert response.json()["error_code"] == "SCAN_NOT_FOUND"

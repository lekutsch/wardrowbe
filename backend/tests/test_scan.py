"""Scan before you buy: comparison rules, verdicts, links, the API and "I bought it"."""

from io import BytesIO
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.item import ClothingItem, ItemStatus
from app.models.scan import PurchaseScan
from app.models.user import User
from app.services import scan_service as svc
from app.services.ai_service import ClothingTags
from tests.test_tryon import _other_user


def _jpeg(color=(30, 60, 200)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (400, 500), color).save(buf, format="JPEG")
    return buf.getvalue()


def _piece(type_, color="blue", formality="casual", **extra) -> ClothingItem:
    return ClothingItem(
        id=uuid4(),
        user_id=uuid4(),
        type=type_,
        primary_color=color,
        colors=[color],
        formality=formality,
        image_path="x.jpg",
        status=ItemStatus.ready,
        wear_count=0,
        favorite=False,
        **extra,
    )


SCAN_JEANS = {"type": "jeans", "primary_color": "blue", "colors": ["blue"], "formality": "casual"}
PLAN = [("casual", 5)]


class TestCompare:
    def test_add_more_clothes_first(self):
        result = svc.compare(SCAN_JEANS, [_piece("t-shirt")], PLAN, [])
        assert result["verdict"] == "add_more"

    def test_same_piece_means_you_may_already_own_it(self):
        items = [
            _piece("jeans", pattern="solid", material="denim"),
            _piece("t-shirt", "white"),
            _piece("sneakers", "white"),
        ]
        scan = {**SCAN_JEANS, "pattern": "solid", "material": "denim"}
        result = svc.compare(scan, items, PLAN, [])
        assert result["verdict"] == "already_own"
        assert result["matches"][0]["label"] == "same"
        assert result["matches"][0]["id"] == str(items[0].id)

    def test_good_fit_makes_outfits_and_fills_a_gap(self):
        items = [_piece("t-shirt", "white"), _piece("shirt", "black"), _piece("sneakers", "white")]
        result = svc.compare(SCAN_JEANS, items, PLAN, [])
        assert result["verdict"] == "good_fit"
        assert result["outfit_count"] == 2  # 2 tops x 1 pair of shoes
        assert len(result["outfits"]) == 2
        kinds = {g["kind"] for g in result["gaps"]}
        assert kinds == {"occasion", "type"}  # bottoms were the next piece; no jeans owned
        assert result["matches"] == []

    def test_second_look_when_it_makes_few_outfits(self):
        items = [_piece("t-shirt", "white"), _piece("shirt", "black")]  # no shoes
        result = svc.compare(SCAN_JEANS, items, PLAN, [])
        assert result["outfit_count"] == 0
        assert result["verdict"] == "second_look"

    def test_dress_code_matters(self):
        formal = {**SCAN_JEANS, "formality": "formal"}
        items = [_piece("t-shirt", "white"), _piece("shirt", "black"), _piece("sneakers")]
        assert svc.compare(formal, items, PLAN, [])["outfit_count"] == 0

    def test_layer_goes_over_existing_outfits(self):
        jacket = {"type": "jacket", "primary_color": "green", "colors": ["green"]}
        items = [_piece("t-shirt"), _piece("jeans", "black"), _piece("sneakers", "white")]
        result = svc.compare(jacket, items, PLAN, [])
        assert result["outfit_count"] == 1
        assert len(result["outfits"][0]["items"]) == 3

    def test_favourite_colour_gap(self):
        items = [_piece("t-shirt", "white"), _piece("shirt", "white"), _piece("sneakers")]
        scan = {**SCAN_JEANS, "primary_color": "red", "colors": ["red"]}
        result = svc.compare(scan, items, PLAN, ["red"])
        assert {"kind": "color", "color": "red", "owned": 0} in result["gaps"]

    def test_similarity_needs_the_same_role(self):
        assert svc.similarity(SCAN_JEANS, _piece("t-shirt")) == 0
        assert svc.similarity(SCAN_JEANS, _piece("pants")) > 0
        assert svc.match_label(0.9) == "same"
        assert svc.match_label(0.72) == "very_close"
        assert svc.match_label(0.55) == "similar"
        assert svc.match_label(0.3) is None


class TestLinks:
    def test_product_image_from_meta_tags(self):
        html = (
            '<html><head><meta property="og:title" content="Linen &amp; cotton shirt">'
            "<meta content='/img/shirt.jpg' property='og:image'></head></html>"
        )
        image, title = svc.product_from_html(html, "https://shop.example/p/1")
        assert image == "https://shop.example/img/shirt.jpg"
        assert title == "Linen & cotton shirt"

    @pytest.mark.parametrize(
        "url",
        [
            "ftp://shop.example/x",
            "http://127.0.0.1/admin",
            "http://localhost:8000/",
            "http://169.254.169.254/latest/meta-data",
            "http://10.0.0.5/",
            "http://user:pw@shop.example/",
        ],
    )
    def test_private_and_odd_links_are_refused(self, url):
        with pytest.raises(svc.ScanLinkError):
            svc.check_url(url)


@pytest.fixture
def vision(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_internal_enabled", True)
    monkeypatch.setattr(settings, "ai_base_url", "https://ai.example/v1")
    monkeypatch.setattr(settings, "ai_vision_model", "vision/model")
    calls = []

    async def analyze(path, locale, endpoints):
        calls.append(path)
        return ClothingTags(
            type="jeans",
            primary_color="blue",
            colors=["blue"],
            formality="casual",
            description="Blue jeans",
            confidence=0.9,
        )

    monkeypatch.setattr(svc, "analyze", analyze)
    return calls


@pytest.fixture
def inline(monkeypatch, session_maker):
    """Runs scans right away against the test database instead of in the background."""
    pending = []
    monkeypatch.setattr(svc, "start", lambda scan_id, _maker: pending.append(scan_id))

    async def finish():
        for scan_id in pending:
            await svc.run(scan_id, session_maker)
        pending.clear()

    return finish


async def _ready(db: AsyncSession, user: User, type_: str, color="white"):
    db.add(
        ClothingItem(
            user_id=user.id,
            type=type_,
            primary_color=color,
            colors=[color],
            formality="casual",
            image_path=f"{user.id}/{type_}.jpg",
            status=ItemStatus.ready,
        )
    )
    await db.commit()


class TestApi:
    async def test_scan_a_photo_then_buy_it(
        self, client: AsyncClient, db_session, test_user, auth_headers, vision, inline
    ):
        for type_ in ("t-shirt", "shirt", "sneakers"):
            await _ready(db_session, test_user, type_)
        response = await client.post(
            "/api/v1/scans",
            headers=auth_headers,
            files={"photo": ("shop.jpg", _jpeg(), "image/jpeg")},
        )
        assert response.status_code == 202, response.text
        scan_id = response.json()["id"]
        assert response.json()["status"] == "pending"
        await inline()

        body = (await client.get(f"/api/v1/scans/{scan_id}", headers=auth_headers)).json()
        assert body["status"] == "completed", body
        assert body["verdict"] == "good_fit"
        assert body["outfit_count"] == 2
        assert body["tags"]["type"] == "jeans"
        image = await client.get(body["image_url"])
        assert image.status_code == 200

        bought = await client.post(f"/api/v1/scans/{scan_id}/bought", headers=auth_headers)
        assert bought.status_code == 201, bought.text
        item_id = bought.json()["item_id"]
        item = (await client.get(f"/api/v1/items/{item_id}", headers=auth_headers)).json()
        assert item["type"] == "jeans"
        assert item["status"] == "ready"
        assert item["primary_color"] == "blue"
        # Buying twice doesn't add it twice.
        again = await client.post(f"/api/v1/scans/{scan_id}/bought", headers=auth_headers)
        assert again.json()["item_id"] == item_id

    async def test_scan_a_link(
        self, client, db_session, test_user, auth_headers, vision, inline, monkeypatch
    ):
        async def fetch(url):
            assert url == "https://shop.example/p/1"
            return _jpeg(), "Slim jeans"

        monkeypatch.setattr(svc, "fetch_product", fetch)
        response = await client.post(
            "/api/v1/scans", headers=auth_headers, data={"url": "https://shop.example/p/1"}
        )
        assert response.status_code == 202, response.text
        await inline()
        body = (
            await client.get(f"/api/v1/scans/{response.json()['id']}", headers=auth_headers)
        ).json()
        assert body["title"] == "Slim jeans"
        assert body["verdict"] == "add_more"

    async def test_bad_link(self, client, auth_headers, vision):
        response = await client.post(
            "/api/v1/scans", headers=auth_headers, data={"url": "http://127.0.0.1/"}
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "SCAN_LINK_FAILED"

    async def test_exactly_one_source(self, client, auth_headers, vision):
        r = await client.post("/api/v1/scans", headers=auth_headers, data={})
        assert r.json()["error_code"] == "SCAN_ONE_SOURCE"
        r = await client.post(
            "/api/v1/scans",
            headers=auth_headers,
            data={"url": "https://shop.example"},
            files={"photo": ("a.jpg", _jpeg(), "image/jpeg")},
        )
        assert r.json()["error_code"] == "SCAN_ONE_SOURCE"

    async def test_failed_analysis(self, client, auth_headers, vision, inline, monkeypatch):
        async def analyze(path, locale, endpoints):
            return ClothingTags()

        monkeypatch.setattr(svc, "analyze", analyze)
        r = await client.post(
            "/api/v1/scans", headers=auth_headers, files={"photo": ("a.jpg", _jpeg(), "image/jpeg")}
        )
        await inline()
        body = (await client.get(f"/api/v1/scans/{r.json()['id']}", headers=auth_headers)).json()
        assert body["status"] == "failed"
        bought = await client.post(f"/api/v1/scans/{body['id']}/bought", headers=auth_headers)
        assert bought.status_code == 409

    async def test_disabled_without_vision(self, client, auth_headers, monkeypatch):
        monkeypatch.setattr(get_settings(), "ai_internal_enabled", False)
        r = await client.post(
            "/api/v1/scans", headers=auth_headers, files={"photo": ("a.jpg", _jpeg(), "image/jpeg")}
        )
        assert r.status_code == 503
        assert r.json()["error_code"] == "SCAN_DISABLED"

    async def test_private_to_the_owner(
        self, client, db_session, test_user, auth_headers, vision, inline
    ):
        r = await client.post(
            "/api/v1/scans", headers=auth_headers, files={"photo": ("a.jpg", _jpeg(), "image/jpeg")}
        )
        await inline()
        scan_id = r.json()["id"]
        _, other_headers = await _other_user(db_session)
        assert (
            await client.get(f"/api/v1/scans/{scan_id}", headers=other_headers)
        ).status_code == 404
        assert (
            await client.post(f"/api/v1/scans/{scan_id}/bought", headers=other_headers)
        ).status_code == 404
        listed = (await client.get("/api/v1/scans", headers=other_headers)).json()
        assert listed["items"] == []
        image_url = r.json()["image_url"].split("?")[0]
        assert (await client.get(image_url, headers=other_headers)).status_code == 401

    async def test_delete_removes_the_photo(
        self, client, db_session, test_user, auth_headers, vision, inline
    ):
        r = await client.post(
            "/api/v1/scans", headers=auth_headers, files={"photo": ("a.jpg", _jpeg(), "image/jpeg")}
        )
        await inline()
        scan = await db_session.get(PurchaseScan, r.json()["id"])
        path = svc.absolute(scan.image_path)
        assert path.exists()
        assert (
            await client.delete(f"/api/v1/scans/{scan.id}", headers=auth_headers)
        ).status_code == 204
        assert not path.exists()


class TestFetchProduct:
    async def test_follows_the_page_to_its_product_photo(self, monkeypatch):
        monkeypatch.setattr(svc, "_public_host", lambda host: True)
        page = '<meta property="og:image" content="https://cdn.example/p.jpg"><meta property="og:title" content="Coat">'

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "shop.example":
                return httpx.Response(200, text=page, headers={"content-type": "text/html"})
            return httpx.Response(200, content=_jpeg(), headers={"content-type": "image/jpeg"})

        real_client = httpx.AsyncClient

        def client_factory(**kwargs):
            return real_client(transport=httpx.MockTransport(handler), **kwargs)

        monkeypatch.setattr(svc.httpx, "AsyncClient", client_factory)
        image, title = await svc.fetch_product("https://shop.example/coat")
        assert title == "Coat"
        assert image[:2] == b"\xff\xd8"

    async def test_redirect_to_a_private_address_is_refused(self, monkeypatch):
        monkeypatch.setattr(svc, "_public_host", lambda host: host == "shop.example")

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"location": "http://internal.lan/secret"})

        real_client = httpx.AsyncClient
        monkeypatch.setattr(
            svc.httpx,
            "AsyncClient",
            lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
        )
        with pytest.raises(svc.ScanLinkError):
            await svc.fetch_product("https://shop.example/coat")

"""Comprehensive API and business-flow tests for Dessert Groove.

This module is intentionally outside the default ``tests`` directory because it
installs its own temporary database/environment before importing the app. Run it
in its own process:

    .\\.venv\\Scripts\\python.exe -m pytest tests_isolated\\test_comprehensive.py -vv

It never contacts the development database or production media directory.
"""

from __future__ import annotations

import base64
import os
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

TEST_ROOT = Path(tempfile.mkdtemp(prefix="dg_comprehensive_"))
TEST_DB = TEST_ROOT / "test.db"
TEST_MEDIA = TEST_ROOT / "media"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["AUTO_SEED"] = "true"
os.environ["ADMIN_EMAIL"] = "owner@comprehensive.test"
os.environ["ADMIN_PASSWORD"] = "comprehensive-password"
os.environ["ADMIN_NAME"] = "Comprehensive Test Owner"
os.environ["MEDIA_DIR"] = str(TEST_MEDIA)
os.environ["MEDIA_URL_PREFIX"] = "/backend/media"

from fastapi.testclient import TestClient  # noqa: E402

from app.agents.order_tools import OrderToolbox  # noqa: E402
from app.agents.orchestrator import orchestrator  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AgentRun, Order, OrderEvent  # noqa: E402


PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z1XkAAAAASUVORK5CYII="
)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client
    engine.dispose()
    shutil.rmtree(TEST_ROOT, ignore_errors=True)


@pytest.fixture(scope="session")
def auth_client(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@comprehensive.test", "password": "comprehensive-password"},
    )
    assert response.status_code == 200, response.text
    return client


@pytest.fixture(autouse=True)
def _offline_agent_by_default(monkeypatch, request):
    """Keep the suite offline except for the one explicitly-live Gemini test."""
    if "gemini_live_tool_calling" in request.node.name:
        return
    monkeypatch.setattr(settings, "gemini_api_key", None)


@pytest.fixture(scope="session")
def anonymous():
    return TestClient(app)


def expect(response, status=200):
    assert response.status_code == status, f"{response.request.method} {response.request.url}: {response.text}"
    return response


def unique_slug(prefix: str = "test-product") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def unique_phone() -> str:
    return f"9{uuid.uuid4().int % 1_000_000_000:09d}"


def product_payload(name: str | None = None, price: int = 100, **overrides):
    payload = {
        "slug": unique_slug(),
        "name": name or f"Test Product {uuid.uuid4().hex[:6]}",
        "category": "cakes",
        "price": price,
        "unit": "Pc",
        "description": "Comprehensive test product",
        "isAvailable": True,
        "isFeatured": False,
        "sortOrder": 999,
    }
    payload.update(overrides)
    return payload


def create_product(auth_client, price: int = 100, **overrides):
    payload = product_payload(price=price, **overrides)
    return expect(auth_client.post("/api/v1/admin/products", json=payload), 201).json()


def order_payload(product_slug: str, *, quantity: int = 2, phone: str | None = None, **overrides):
    payload = {
        "customer_name": "Comprehensive Customer",
        "customer_phone": phone or unique_phone(),
        "items": [{"product_id": product_slug, "quantity": quantity}],
        "delivery_type": "pickup",
    }
    payload.update(overrides)
    return payload


def create_order(auth_client, product_slug: str, **overrides):
    payload = order_payload(product_slug, **overrides)
    return expect(auth_client.post("/api/v1/admin/orders", json=payload), 201).json()


def chat_order(auth_client, message: str, mode: str = "orders"):
    return expect(
        auth_client.post(
            "/api/v1/admin/assistant/chat",
            json={"message": message, "mode": mode},
        )
    ).json()


# ---------------------------------------------------------------------------
# Public/health/meta endpoints
# ---------------------------------------------------------------------------


def test_health_endpoint(client):
    body = expect(client.get("/health")).json()
    assert body["status"] == "ok"
    assert body["environment"] == "development"


def test_meta_endpoint(client):
    body = expect(client.get("/api/v1/meta")).json()
    assert body["timezone"] == "Asia/Kolkata"
    assert "confirmed" in body["orderStatuses"]
    assert "paid" in body["paymentStatuses"]


def test_public_catalogue_endpoint(client):
    body = expect(client.get("/api/v1/public/catalogue")).json()
    assert len(body["categories"]) == 10
    assert len(body["products"]) == 63
    assert body["generatedAt"]
    product = body["products"][0]
    assert product["id"] == product["slug"]
    assert isinstance(product["price"], int)
    assert product["image"]


def test_public_product_detail_and_missing_product(client):
    found = expect(client.get("/api/v1/public/products/cookie-choc-chip")).json()
    assert found["slug"] == "cookie-choc-chip"
    assert found["categoryName"]
    missing = client.get("/api/v1/public/products/does-not-exist")
    assert missing.status_code == 404


def test_public_order_request_success_and_server_side_pricing(client):
    product = expect(client.get("/api/v1/public/products/cookie-choc-chip")).json()
    phone = unique_phone()
    response = expect(
        client.post(
            "/api/v1/public/order-requests",
            json={
                "customer_name": "Website Customer",
                "customer_phone": phone,
                "items": [{"product_id": "cookie-choc-chip", "quantity": 2}],
                "delivery_type": "delivery",
                "delivery_address": "1 Test Street",
            },
        ),
        201,
    )
    order = response.json()
    assert order["status"] == "pending_confirmation"
    assert order["source"] == "website"
    assert order["customer"]["phone"] == f"+91{phone}"
    assert order["total"] == product["price"] * 2
    assert order["items"][0]["lineTotal"] == product["price"] * 2


def test_public_order_request_rejects_custom_items(client):
    response = client.post(
        "/api/v1/public/order-requests",
        json={
            "customer_name": "Custom Customer",
            "customer_phone": unique_phone(),
            "items": [{"quantity": 1, "custom_name": "Custom Cake"}],
        },
    )
    assert response.status_code == 400
    assert "Custom items" in response.json()["detail"]


def test_public_order_request_rejects_unknown_product(client):
    response = client.post(
        "/api/v1/public/order-requests",
        json=order_payload("unknown-product-slug"),
    )
    assert response.status_code == 409
    assert "unavailable" in response.json()["detail"].lower()


def test_public_order_request_missing_and_invalid_fields(client):
    for payload in (
        {"customer_phone": unique_phone(), "items": [{"product_id": "cookie-choc-chip", "quantity": 1}]},
        {"customer_name": "No Items", "customer_phone": unique_phone(), "items": []},
        {
            "customer_name": "Bad Delivery",
            "customer_phone": unique_phone(),
            "items": [{"product_id": "cookie-choc-chip", "quantity": 1}],
            "delivery_type": "drone",
        },
        {
            "customer_name": "Bad Quantity",
            "customer_phone": unique_phone(),
            "items": [{"product_id": "cookie-choc-chip", "quantity": 0}],
        },
    ):
        response = client.post("/api/v1/public/order-requests", json=payload)
        assert response.status_code == 422, response.text


# ---------------------------------------------------------------------------
# Authentication and authorization
# ---------------------------------------------------------------------------


def test_login_success_and_session_cookie_flags(anonymous):
    response = expect(
        anonymous.post(
            "/api/v1/auth/login",
            json={"email": "owner@comprehensive.test", "password": "comprehensive-password"},
        )
    )
    cookie = response.headers.get("set-cookie", "")
    assert "dg_session=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    anonymous.post("/api/v1/auth/logout")


def test_login_invalid_credentials(anonymous):
    for email, password in (
        ("owner@comprehensive.test", "wrong-password"),
        ("missing@comprehensive.test", "comprehensive-password"),
    ):
        response = anonymous.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        assert response.status_code == 401


def test_auth_me_and_logout(anonymous):
    assert anonymous.get("/api/v1/auth/me").status_code == 401
    expect(
        anonymous.post(
            "/api/v1/auth/login",
            json={"email": "owner@comprehensive.test", "password": "comprehensive-password"},
        )
    )
    me = expect(anonymous.get("/api/v1/auth/me")).json()
    assert me["email"] == "owner@comprehensive.test"
    expect(anonymous.post("/api/v1/auth/logout"), 204)
    assert anonymous.get("/api/v1/auth/me").status_code == 401


ADMIN_GET_ENDPOINTS = [
    "/api/v1/admin/categories",
    "/api/v1/admin/products",
    "/api/v1/admin/dashboard/summary",
    "/api/v1/admin/customers",
    "/api/v1/admin/orders",
    "/api/v1/admin/orders/1",
    "/api/v1/admin/proposals",
    "/api/v1/admin/proposals/1",
    "/api/v1/admin/agent-runs",
    "/api/v1/admin/marketing/drafts",
]

ADMIN_POST_ENDPOINTS = [
    ("/api/v1/admin/products", {"json": product_payload()}),
    ("/api/v1/admin/products/no-such-product/image", {"files": {"file": ("a.png", PNG_BYTES, "image/png")}}),
    ("/api/v1/admin/orders", {"json": order_payload("cookie-choc-chip")}),
    ("/api/v1/admin/orders/1/status", {"json": {"status": "confirmed"}}),
    ("/api/v1/admin/orders/1/payments", {"json": {"amount": 10, "method": "upi", "status": "paid"}}),
    ("/api/v1/admin/assistant/chat", {"json": {"message": "hello", "mode": "auto"}}),
    ("/api/v1/admin/order-intake/parse", {"json": {"message": "hello"}}),
    ("/api/v1/admin/proposals/1/approve", {}),
    ("/api/v1/admin/proposals/1/reject", {"json": {"reason": "test"}}),
    ("/api/v1/admin/marketing/drafts", {"json": {"title": "t", "body": "b"}}),
]

ADMIN_PATCH_DELETE_ENDPOINTS = [
    ("PATCH", "/api/v1/admin/products/no-such-product", {"json": {"price": 1}}),
    ("DELETE", "/api/v1/admin/products/no-such-product", {}),
    ("PATCH", "/api/v1/admin/proposals/1", {"json": {"payload": {}}}),
]


@pytest.mark.parametrize("path", ADMIN_GET_ENDPOINTS)
def test_admin_get_endpoints_require_auth(anonymous, path):
    assert anonymous.get(path).status_code == 401


@pytest.mark.parametrize("path,kwargs", ADMIN_POST_ENDPOINTS, ids=[p[0] for p in ADMIN_POST_ENDPOINTS])
def test_admin_post_endpoints_require_auth(anonymous, path, kwargs):
    assert anonymous.post(path, **kwargs).status_code == 401


@pytest.mark.parametrize(
    "method,path,kwargs",
    ADMIN_PATCH_DELETE_ENDPOINTS,
    ids=[f"{m} {p}" for m, p, _ in ADMIN_PATCH_DELETE_ENDPOINTS],
)
def test_admin_mutation_endpoints_require_auth(anonymous, method, path, kwargs):
    assert anonymous.request(method, path, **kwargs).status_code == 401


# ---------------------------------------------------------------------------
# Product catalogue management
# ---------------------------------------------------------------------------


def test_admin_categories_endpoint(auth_client):
    categories = expect(auth_client.get("/api/v1/admin/categories")).json()
    assert len(categories) == 10
    assert {c["slug"] for c in categories} >= {"cakes", "muffins", "cupcakes"}


def test_admin_products_filters(auth_client):
    all_products = expect(auth_client.get("/api/v1/admin/products")).json()
    assert len(all_products) == 63
    cakes = expect(auth_client.get("/api/v1/admin/products?category=cakes")).json()
    assert cakes and all(p["category"] == "cakes" for p in cakes)
    cookies = expect(auth_client.get("/api/v1/admin/products?q=cookie")).json()
    assert cookies and all("cookie" in p["name"].lower() or "cookie" in p["slug"] for p in cookies)


def test_product_create_edit_archive_and_public_visibility(auth_client):
    created = create_product(auth_client, price=1234, name="Comprehensive Test Cake")
    slug = created["slug"]
    assert created["price"] == 1234
    assert created["isAvailable"] is True

    public = expect(auth_client.get(f"/api/v1/public/products/{slug}")).json()
    assert public["price"] == 1234

    edited = expect(
        auth_client.patch(
            f"/api/v1/admin/products/{slug}",
            json={"name": "Edited Test Cake", "price": 1500, "description": "Edited"},
        )
    ).json()
    assert edited["name"] == "Edited Test Cake"
    assert edited["price"] == 1500
    assert expect(auth_client.get(f"/api/v1/public/products/{slug}")).json()["price"] == 1500

    archived = expect(auth_client.delete(f"/api/v1/admin/products/{slug}")).json()
    assert archived["isAvailable"] is False
    assert auth_client.get(f"/api/v1/public/products/{slug}").status_code == 404
    catalogue = expect(auth_client.get("/api/v1/public/catalogue")).json()
    assert all(p["slug"] != slug for p in catalogue["products"])
    archived_list = expect(auth_client.get("/api/v1/admin/products?include_archived=true")).json()
    assert any(p["slug"] == slug for p in archived_list)


def test_product_duplicate_slug_is_made_unique(auth_client):
    slug = unique_slug("duplicate")
    first = expect(
        auth_client.post(
            "/api/v1/admin/products",
            json=product_payload(slug=slug, name="First Duplicate"),
        ),
        201,
    ).json()
    second = expect(
        auth_client.post(
            "/api/v1/admin/products",
            json=product_payload(slug=slug, name="Second Duplicate"),
        ),
        201,
    ).json()
    assert first["slug"] == slug
    assert second["slug"] == f"{slug}-2"


def test_product_invalid_inputs(auth_client):
    negative = auth_client.post("/api/v1/admin/products", json=product_payload(price=-1))
    assert negative.status_code == 422
    blank_payload = product_payload()
    blank_payload["name"] = ""
    blank_name = auth_client.post("/api/v1/admin/products", json=blank_payload)
    assert blank_name.status_code == 422
    unknown_category = auth_client.post(
        "/api/v1/admin/products",
        json=product_payload(category="not-a-category"),
    )
    assert unknown_category.status_code == 400


def test_product_patch_and_delete_missing(auth_client):
    assert auth_client.patch("/api/v1/admin/products/missing-product", json={"price": 1}).status_code == 404
    assert auth_client.delete("/api/v1/admin/products/missing-product").status_code == 404


def test_malformed_json_is_rejected(auth_client):
    response = auth_client.post(
        "/api/v1/admin/products",
        content='{"name": ',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Image upload and retrieval
# ---------------------------------------------------------------------------


def test_image_upload_and_backend_retrieval(auth_client):
    product = create_product(auth_client, price=100)
    uploaded = expect(
        auth_client.post(
            f"/api/v1/admin/products/{product['slug']}/image",
            files={"file": ("test.png", PNG_BYTES, "image/png")},
        )
    ).json()
    assert uploaded["image"].startswith("/backend/media/")
    assert uploaded["imageKey"]
    filename = Path(uploaded["image"]).name
    stored = expect(auth_client.get(f"/media/{filename}"))
    assert stored.content == PNG_BYTES
    assert stored.headers["content-type"].startswith("image/png")


def test_image_upload_rejects_invalid_type_empty_and_oversized(auth_client):
    product = create_product(auth_client, price=100)
    endpoint = f"/api/v1/admin/products/{product['slug']}/image"
    invalid = auth_client.post(endpoint, files={"file": ("test.txt", b"hello", "text/plain")})
    assert invalid.status_code == 415
    empty = auth_client.post(endpoint, files={"file": ("empty.png", b"", "image/png")})
    assert empty.status_code == 400
    oversized = auth_client.post(
        endpoint,
        files={"file": ("large.png", b"x" * (settings.max_upload_bytes + 1), "image/png")},
    )
    assert oversized.status_code == 413


# ---------------------------------------------------------------------------
# Orders, transitions, payments, and summary calculations
# ---------------------------------------------------------------------------


def test_manual_order_creation_detail_and_custom_item(auth_client):
    product = create_product(auth_client, price=250)
    order = create_order(auth_client, product["slug"], quantity=2)
    assert order["status"] == "pending_confirmation"
    assert order["source"] == "manual"
    assert order["total"] == 500
    detail = expect(auth_client.get(f"/api/v1/admin/orders/{order['id']}")).json()
    assert detail["orderNumber"] == order["orderNumber"]
    assert detail["items"][0]["quantity"] == 2

    custom = expect(
        auth_client.post(
            "/api/v1/admin/orders",
            json={
                "customer_name": "Custom Order",
                "customer_phone": unique_phone(),
                "items": [
                    {
                        "quantity": 2,
                        "custom_name": "Custom Celebration Cake",
                        "custom_unit": "1 kg",
                        "custom_price": 750,
                    }
                ],
                "delivery_type": "pickup",
                "source": "manual",
            },
        ),
        201,
    ).json()
    assert custom["total"] == 1500
    assert custom["items"][0]["isCustom"] is True


def test_order_list_filters_and_customer_search(auth_client):
    product = create_product(auth_client, price=100)
    phone = unique_phone()
    order = create_order(auth_client, product["slug"], phone=phone)
    listed = expect(auth_client.get(f"/api/v1/admin/orders?q={phone}")).json()
    assert listed["total"] == 1
    assert listed["orders"][0]["id"] == order["id"]
    filtered = expect(auth_client.get("/api/v1/admin/orders?status=pending_confirmation")).json()
    assert all(o["status"] == "pending_confirmation" for o in filtered["orders"])
    customer = expect(auth_client.get(f"/api/v1/admin/customers?q={phone}")).json()
    assert any(c["phone"] == f"+91{phone}" for c in customer)


def test_order_status_transitions_and_invalid_transition(auth_client):
    product = create_product(auth_client, price=100)
    order = create_order(auth_client, product["slug"])
    order_id = order["id"]

    confirmed = expect(
        auth_client.post(f"/api/v1/admin/orders/{order_id}/status", json={"status": "confirmed"})
    ).json()
    assert confirmed["status"] == "confirmed"
    assert confirmed["confirmedAt"]

    in_production = expect(
        auth_client.post(f"/api/v1/admin/orders/{order_id}/status", json={"status": "in_production"})
    ).json()
    assert in_production["status"] == "in_production"

    invalid = auth_client.post(f"/api/v1/admin/orders/{order_id}/status", json={"status": "delivered"})
    assert invalid.status_code == 409

    ready = expect(
        auth_client.post(f"/api/v1/admin/orders/{order_id}/status", json={"status": "ready"})
    ).json()
    assert ready["status"] == "ready"
    out = expect(
        auth_client.post(f"/api/v1/admin/orders/{order_id}/status", json={"status": "out_for_delivery"})
    ).json()
    assert out["status"] == "out_for_delivery"
    delivered = expect(
        auth_client.post(f"/api/v1/admin/orders/{order_id}/status", json={"status": "delivered"})
    ).json()
    assert delivered["status"] == "delivered"

    invalid_status = auth_client.post(
        f"/api/v1/admin/orders/{order_id}/status",
        json={"status": "teleported"},
    )
    assert invalid_status.status_code == 422


def test_payment_tracking_and_order_balance(auth_client):
    product = create_product(auth_client, price=100)
    order = create_order(auth_client, product["slug"], quantity=2)
    order_id = order["id"]
    before = expect(auth_client.get("/api/v1/admin/dashboard/summary")).json()

    first = expect(
        auth_client.post(
            f"/api/v1/admin/orders/{order_id}/payments",
            json={"amount": 75, "method": "upi", "status": "paid", "reference": "TEST-1"},
        ),
        201,
    ).json()
    assert first["amount"] == 75
    assert first["status"] == "paid"
    assert first["paidAt"]

    detail = expect(auth_client.get(f"/api/v1/admin/orders/{order_id}")).json()
    assert detail["paidAmount"] == 75
    assert detail["balance"] == 125

    second = expect(
        auth_client.post(
            f"/api/v1/admin/orders/{order_id}/payments",
            json={"amount": 125, "method": "cash", "status": "paid"},
        ),
        201,
    ).json()
    assert second["amount"] == 125
    final = expect(auth_client.get(f"/api/v1/admin/orders/{order_id}")).json()
    assert final["paidAmount"] == 200
    assert final["balance"] == 0

    after = expect(auth_client.get("/api/v1/admin/dashboard/summary")).json()
    assert after["collectedRevenue"] - before["collectedRevenue"] >= 200
    with SessionLocal() as db:
        events = db.scalars(select(OrderEvent).where(OrderEvent.order_id == order_id)).all()
        assert sum(1 for e in events if e.event_type == "payment_recorded") == 2
        order_row = db.get(Order, order_id)
        assert order_row is not None
        assert sum(p.amount_paise for p in order_row.payments if p.status == "paid") == 20000

    invalid = auth_client.post(
        f"/api/v1/admin/orders/{order_id}/payments",
        json={"amount": 0, "method": "upi", "status": "paid"},
    )
    assert invalid.status_code == 422


def test_payment_rejected_for_cancelled_order(auth_client):
    product = create_product(auth_client, price=100)
    order = create_order(auth_client, product["slug"])
    expect(
        auth_client.post(f"/api/v1/admin/orders/{order['id']}/status", json={"status": "cancelled"})
    )
    response = auth_client.post(
        f"/api/v1/admin/orders/{order['id']}/payments",
        json={"amount": 10, "method": "upi", "status": "paid"},
    )
    assert response.status_code == 409


def test_business_summary_calculations(auth_client):
    before = expect(auth_client.get("/api/v1/admin/dashboard/summary")).json()
    product = create_product(auth_client, price=300)
    delivery_date = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    order = create_order(
        auth_client,
        product["slug"],
        quantity=2,
        delivery_type="delivery",
        delivery_address="1 Test Street, Pune",
        delivery_date=delivery_date,
    )
    after_order = expect(auth_client.get("/api/v1/admin/dashboard/summary")).json()
    assert after_order["todayOrders"] - before["todayOrders"] == 1
    assert after_order["pendingConfirmation"] - before["pendingConfirmation"] == 1
    assert after_order["upcomingDeliveries"] - before["upcomingDeliveries"] == 1
    assert after_order["bookedValue"] - before["bookedValue"] == 600
    assert after_order["outstanding"] - before["outstanding"] == 600

    proposal_message = (
        f"Hi my name is Summary Customer. Phone {unique_phone()}. "
        "1 x Traditional Black Forest for pickup tomorrow."
    )
    proposal = chat_order(auth_client, proposal_message)
    assert proposal["proposal_id"]
    after_proposal = expect(auth_client.get("/api/v1/admin/dashboard/summary")).json()
    assert after_proposal["pendingApprovals"] - before["pendingApprovals"] == 1

    expect(
        auth_client.post(f"/api/v1/admin/orders/{order['id']}/status", json={"status": "cancelled"})
    )
    after_cancel = expect(auth_client.get("/api/v1/admin/dashboard/summary")).json()
    assert after_cancel["bookedValue"] - before["bookedValue"] == 0
    assert after_cancel["pendingConfirmation"] - before["pendingConfirmation"] == 0
    assert after_cancel["outstanding"] - before["outstanding"] == 0


# ---------------------------------------------------------------------------
# Historical order pricing
# ---------------------------------------------------------------------------


def test_historical_order_pricing_survives_catalogue_price_change(auth_client):
    product = create_product(auth_client, price=100)
    order = create_order(auth_client, product["slug"], quantity=2)
    assert order["total"] == 200

    expect(
        auth_client.patch(f"/api/v1/admin/products/{product['slug']}", json={"price": 175})
    )
    historical = expect(auth_client.get(f"/api/v1/admin/orders/{order['id']}")).json()
    assert historical["total"] == 200
    assert historical["items"][0]["unitPrice"] == 100
    assert historical["items"][0]["lineTotal"] == 200

    new_order = create_order(auth_client, product["slug"], quantity=2)
    assert new_order["total"] == 350

    expect(auth_client.delete(f"/api/v1/admin/products/{product['slug']}"))
    still_historical = expect(auth_client.get(f"/api/v1/admin/orders/{order['id']}")).json()
    assert still_historical["total"] == 200
    assert still_historical["items"][0]["name"]


# ---------------------------------------------------------------------------
# Agent proposals, approval, rejection, and tooling
# ---------------------------------------------------------------------------


def test_order_proposal_generation_does_not_create_order(auth_client):
    before = expect(auth_client.get("/api/v1/admin/orders")).json()["total"]
    phone = unique_phone()
    reply = chat_order(
        auth_client,
        f"Hi my name is Proposal Customer. Phone {phone}. "
        "2 x Traditional Black Forest for pickup tomorrow.",
    )
    assert reply["agent"] == "order_agent"
    assert reply["proposal_id"]
    proposal_id = reply["proposal_id"]

    after = expect(auth_client.get("/api/v1/admin/orders")).json()["total"]
    assert after == before

    proposals = expect(auth_client.get("/api/v1/admin/proposals?status=pending")).json()
    assert any(p["id"] == proposal_id for p in proposals)
    detail = expect(auth_client.get(f"/api/v1/admin/proposals/{proposal_id}")).json()
    assert detail["status"] == "pending"
    assert detail["actionType"] == "create_order"
    assert detail["payload"]["customer_phone"] == phone
    assert detail["payload"]["items"][0]["quantity"] == 2


def test_agent_retrieves_orders_with_natural_language_filters(auth_client):
    product = create_product(auth_client, price=150)
    token = uuid.uuid4().hex[:6]
    customer_name = f"Retrieval {token}"
    phone = unique_phone()
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    order = create_order(
        auth_client,
        product["slug"],
        customer_name=customer_name,
        phone=phone,
        delivery_date=tomorrow,
    )

    all_reply = chat_order(auth_client, "Show me all orders")
    assert all_reply["agent"] == "order_agent"
    all_data = all_reply["data"]
    assert all_data["tool_calls"][0]["name"] == "find_orders"
    assert any(o["id"] == order["id"] for o in all_data["orders"])
    assert order["orderNumber"] in all_reply["message"]

    customer_reply = chat_order(auth_client, f"Find {customer_name}'s orders")
    customer_data = customer_reply["data"]
    assert customer_data["count"] >= 1
    assert any(o["id"] == order["id"] for o in customer_data["orders"])
    assert all(o["customer"]["name"] == customer_name for o in customer_data["orders"])
    assert customer_name in customer_reply["message"]

    combined_reply = chat_order(auth_client, f"Show pending orders for {customer_name}")
    combined_data = combined_reply["data"]
    assert combined_data["count"] >= 1
    assert all(o["customer"]["name"] == customer_name for o in combined_data["orders"])
    assert all(o["status"] == "pending_confirmation" for o in combined_data["orders"])

    pending_reply = chat_order(auth_client, "Show pending orders")
    pending_data = pending_reply["data"]
    assert any(o["id"] == order["id"] for o in pending_data["orders"])
    assert all(o["status"] == "pending_confirmation" for o in pending_data["orders"])

    today_order = create_order(
        auth_client,
        product["slug"],
        customer_name=f"Today {token}",
        phone=unique_phone(),
        delivery_date=datetime.now(timezone.utc).isoformat(),
    )
    auto_reply = expect(
        auth_client.post(
            "/api/v1/admin/assistant/chat",
            json={"message": "Show today's orders", "mode": "auto"},
        )
    ).json()
    assert auto_reply["agent"] == "order_agent"
    assert auto_reply["data"]["tool_calls"][0]["name"] == "find_orders"
    assert any(o["id"] == today_order["id"] for o in auto_reply["data"]["orders"])

    tomorrow_reply = chat_order(auth_client, "Show tomorrow's orders")
    tomorrow_data = tomorrow_reply["data"]
    assert any(o["id"] == order["id"] for o in tomorrow_data["orders"])
    assert tomorrow_reply["message"].startswith("I found")

    completed = create_order(
        auth_client,
        product["slug"],
        customer_name=f"Completed {token}",
        phone=unique_phone(),
        delivery_date=tomorrow,
    )
    for status in ("confirmed", "in_production", "ready", "delivered"):
        expect(
            auth_client.post(
                f"/api/v1/admin/orders/{completed['id']}/status",
                json={"status": status},
            )
        )

    completed_reply = chat_order(auth_client, "Show completed orders")
    completed_data = completed_reply["data"]
    assert any(o["id"] == completed["id"] for o in completed_data["orders"])
    assert all(o["status"] == "delivered" for o in completed_data["orders"])


def test_agent_retrieves_orders_handles_empty_results(auth_client):
    unique_name = f"Zzz{uuid.uuid4().hex[:10]}"
    reply = chat_order(auth_client, f"Find {unique_name}'s orders")
    assert reply["agent"] == "order_agent"
    assert reply["data"]["count"] == 0
    assert reply["data"]["orders"] == []
    assert reply["data"]["tool_calls"][0]["name"] == "find_orders"
    assert "no orders" in reply["message"].lower()


def test_find_orders_tool_is_registered_and_reuses_order_service(auth_client):
    product = create_product(auth_client, price=120)
    order = create_order(auth_client, product["slug"])
    with SessionLocal() as db:
        registry = OrderToolbox(db=db).build()
        assert "find_orders" in {declaration["name"] for declaration in registry.declarations()}
        result = registry.execute("find_orders", {"customer": order["orderNumber"]})
        assert result["count"] == 1
        assert result["orders"][0]["id"] == order["id"]
        assert result["filters"]["customer"] == order["orderNumber"]


def test_order_intake_parse_incomplete_and_complete(auth_client):
    incomplete = expect(
        auth_client.post(
            "/api/v1/admin/order-intake/parse",
            json={"message": "I want 2 black forest for tomorrow"},
        )
    ).json()
    assert incomplete["agent"] == "order_agent"
    assert incomplete["proposal_id"] is None
    missing = (incomplete.get("data") or {}).get("missingFields") or (incomplete.get("data") or {}).get("missing_fields") or []
    assert missing
    assert any(word in incomplete["message"].lower() for word in ("name", "phone", "information", "need"))

    complete = expect(
        auth_client.post(
            "/api/v1/admin/order-intake/parse",
            json={
                "message": (
                    f"Hi my name is Intake Customer. Phone {unique_phone()}. "
                    "1 x Traditional Black Forest for pickup tomorrow."
                )
            },
        )
    ).json()
    assert complete["proposal_id"]


def test_proposal_edit_then_approval(auth_client):
    phone = unique_phone()
    reply = chat_order(
        auth_client,
        f"Hi my name is Edit Customer. Phone {phone}. "
        "1 x Traditional Black Forest for pickup tomorrow.",
    )
    proposal_id = reply["proposal_id"]
    assert proposal_id

    detail = expect(auth_client.get(f"/api/v1/admin/proposals/{proposal_id}")).json()
    payload = dict(detail["payload"])
    payload["items"] = [{"product_id": "cake-black-forest", "quantity": 3}]
    payload["notes"] = "Owner edited quantity"
    edited = expect(
        auth_client.patch(
            f"/api/v1/admin/proposals/{proposal_id}",
            json={"payload": payload, "summary": "Edited proposal for 3 cakes"},
        )
    ).json()
    assert edited["summary"] == "Edited proposal for 3 cakes"
    assert edited["payload"]["items"][0]["quantity"] == 3

    order = expect(auth_client.post(f"/api/v1/admin/proposals/{proposal_id}/approve")).json()
    assert order["status"] == "confirmed"
    assert order["items"][0]["quantity"] == 3
    assert order["notes"] == "Owner edited quantity"
    resolved = expect(auth_client.get(f"/api/v1/admin/proposals/{proposal_id}")).json()
    assert resolved["status"] == "approved"
    assert resolved["resolvedAt"]
    second = auth_client.post(f"/api/v1/admin/proposals/{proposal_id}/approve")
    assert second.status_code == 409


def test_proposal_rejection_prevents_approval_and_order(auth_client):
    before = expect(auth_client.get("/api/v1/admin/orders")).json()["total"]
    reply = chat_order(
        auth_client,
        f"Hi my name is Reject Customer. Phone {unique_phone()}. "
        "1 x Traditional Black Forest for pickup tomorrow.",
    )
    proposal_id = reply["proposal_id"]
    assert proposal_id
    rejected = expect(
        auth_client.post(
            f"/api/v1/admin/proposals/{proposal_id}/reject",
            json={"reason": "Customer details need correction"},
        )
    ).json()
    assert rejected["status"] == "rejected"
    assert rejected["rejectionReason"] == "Customer details need correction"
    assert auth_client.post(f"/api/v1/admin/proposals/{proposal_id}/approve").status_code == 409
    after = expect(auth_client.get("/api/v1/admin/orders")).json()["total"]
    assert after == before


def test_missing_proposal_returns_404(auth_client):
    assert auth_client.get("/api/v1/admin/proposals/999999").status_code == 404
    assert auth_client.patch("/api/v1/admin/proposals/999999", json={"payload": {}}).status_code == 404
    assert auth_client.post("/api/v1/admin/proposals/999999/approve").status_code == 404
    assert auth_client.post(
        "/api/v1/admin/proposals/999999/reject",
        json={"reason": "missing"},
    ).status_code == 404


def test_custom_item_proposal_requires_owner_price_and_supports_priced_custom_item(auth_client):
    reply = chat_order(
        auth_client,
        f"Hi my name is Custom Cake Customer. Phone {unique_phone()}. "
        "1 x Traditional Black Forest for pickup tomorrow.",
    )
    proposal_id = reply["proposal_id"]
    detail = expect(auth_client.get(f"/api/v1/admin/proposals/{proposal_id}")).json()
    base_payload = dict(detail["payload"])

    missing_price_payload = dict(base_payload)
    missing_price_payload["items"] = [
        {"quantity": 2, "custom_name": "Custom Cake", "custom_unit": "1 kg"}
    ]
    expect(
        auth_client.patch(
            f"/api/v1/admin/proposals/{proposal_id}",
            json={"payload": missing_price_payload},
        )
    )
    failed = auth_client.post(f"/api/v1/admin/proposals/{proposal_id}/approve")
    assert failed.status_code == 422
    assert "price" in failed.json()["detail"].lower()
    assert expect(auth_client.get(f"/api/v1/admin/proposals/{proposal_id}")).json()["status"] == "pending"

    priced_payload = dict(base_payload)
    priced_payload["items"] = [
        {
            "quantity": 2,
            "custom_name": "Custom Cake",
            "custom_unit": "1 kg",
            "custom_price": 500,
        }
    ]
    expect(
        auth_client.patch(
            f"/api/v1/admin/proposals/{proposal_id}",
            json={"payload": priced_payload},
        )
    )
    order = expect(auth_client.post(f"/api/v1/admin/proposals/{proposal_id}/approve")).json()
    assert order["total"] == 1000
    assert order["items"][0]["isCustom"] is True
    assert order["items"][0]["unitPrice"] == 500


def test_agent_does_not_invent_custom_cake_price(auth_client):
    reply = chat_order(
        auth_client,
        f"Hi my name is Custom Enquiry. Phone {unique_phone()}. I need a custom cake.",
    )
    assert reply["proposal_id"] is None
    assert "custom cake" in reply["message"].lower() or "owner-approved" in reply["message"].lower()


def test_agent_runs_are_recorded(auth_client):
    runs = expect(auth_client.get("/api/v1/admin/agent-runs?limit=5")).json()
    assert runs
    assert {"id", "conversationId", "agent", "model", "status", "latencyMs", "createdAt"} <= set(runs[0])
    assert auth_client.get("/api/v1/admin/agent-runs?limit=0").status_code == 422


def test_business_and_marketing_agents(auth_client):
    business = expect(
        auth_client.post(
            "/api/v1/admin/assistant/chat",
            json={"message": "Show me revenue and pending approvals", "mode": "business"},
        )
    ).json()
    assert business["agent"] == "business_agent"
    assert "Booked order value" in business["message"]
    assert "Collected revenue" in business["message"]

    marketing = expect(
        auth_client.post(
            "/api/v1/admin/assistant/chat",
            json={"message": "Write an Instagram caption for our chocolate bars", "mode": "marketing"},
        )
    ).json()
    assert marketing["agent"] == "marketing_agent"
    assert "Dessert Groove" in marketing["message"]

    auto = expect(
        auth_client.post(
            "/api/v1/admin/assistant/chat",
            json={"message": "How much revenue did we collect?", "mode": "auto"},
        )
    ).json()
    assert auto["agent"] == "business_agent"


def test_marketing_draft_endpoints(auth_client):
    before = expect(auth_client.get("/api/v1/admin/marketing/drafts")).json()
    created = expect(
        auth_client.post(
            "/api/v1/admin/marketing/drafts",
            json={
                "platform": "instagram",
                "title": "Comprehensive draft",
                "body": "A grounded post body.",
                "hashtags": "#DessertGroove",
            },
        ),
        201,
    ).json()
    assert created["status"] == "draft"
    after = expect(auth_client.get("/api/v1/admin/marketing/drafts")).json()
    assert len(after) == len(before) + 1
    assert any(d["id"] == created["id"] for d in after)


def test_agent_tool_registry_declarations_and_guarded_execution():
    with SessionLocal() as db:
        registry = OrderToolbox(db=db).build()
        names = {declaration["name"] for declaration in registry.declarations()}
        assert {
            "search_catalogue",
            "get_product",
            "find_customer_by_phone",
            "get_business_rules",
            "create_order_proposal",
        } <= names
        results = registry.execute("search_catalogue", {"query": "black forest"})
        assert results and any("black forest" in p["name"].lower() for p in results)
        rules = registry.execute("get_business_rules", {})
        assert rules["currency"] == "INR"
        with pytest.raises(ValueError):
            registry.execute("execute_arbitrary_sql", {"sql": "DROP TABLE products"})


def test_deterministic_fallback_when_gemini_unavailable(auth_client, monkeypatch):
    if settings.gemini_api_key:
        pytest.skip("A real Gemini key is configured; live Gemini test covers this path.")
    before_model = "deterministic-fallback"
    reply = chat_order(
        auth_client,
        f"Hi my name is Fallback Customer. Phone {unique_phone()}. "
        "1 x Traditional Black Forest for pickup tomorrow.",
    )
    assert reply["agent"] == "order_agent"
    assert reply["proposal_id"]
    with SessionLocal() as db:
        run = db.scalars(select(AgentRun).order_by(AgentRun.id.desc())).first()
        assert run is not None
        assert run.model == before_model


def test_deterministic_fallback_when_gemini_call_fails(auth_client, monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("simulated Gemini outage")

    monkeypatch.setattr(settings, "gemini_api_key", "simulated-key")
    monkeypatch.setattr(orchestrator, "_run_gemini_order", fail)
    reply = chat_order(
        auth_client,
        f"Hi my name is Outage Customer. Phone {unique_phone()}. "
        "1 x Traditional Black Forest for pickup tomorrow.",
    )
    assert reply["agent"] == "order_agent"
    assert reply["proposal_id"]


@pytest.mark.skipif(not settings.gemini_api_key, reason="GEMINI_API_KEY is not configured")
def test_gemini_live_tool_calling(auth_client):
    reply = chat_order(
        auth_client,
        f"Hi my name is Gemini Customer. Phone {unique_phone()}. "
        "1 x Traditional Black Forest for pickup tomorrow.",
    )
    assert reply["agent"] == "order_agent"
    assert reply["proposal_id"]
    assert reply["data"] is not None
    assert reply["data"].get("tool_calls")


def test_gemini_tool_loop_with_mocked_client(auth_client, monkeypatch):
    """Exercise the real Gemini tool-loop code path without a network call."""
    import google.genai as genai
    from google.genai import types

    phone = unique_phone()

    class FakeCall:
        name = "create_order_proposal"
        args = {
            "customer_name": "Gemini Mock Customer",
            "customer_phone": phone,
            "items": [{"product_id": "cake-black-forest", "quantity": 1}],
            "delivery_type": "pickup",
        }

    class FakeResponse:
        def __init__(self, calls=None, text=None):
            self.function_calls = calls
            self.text = text
            self.candidates = (
                [types.Candidate(content=types.Content(role="model", parts=[types.Part(text="")]))]
                if calls
                else []
            )

    class FakeModels:
        def __init__(self):
            self.calls = 0

        def generate_content(self, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                return FakeResponse(calls=[FakeCall()])
            return FakeResponse(text="Proposal created for your review.")

    class FakeClient:
        def __init__(self, api_key=None, **_kwargs):
            assert api_key
            self.models = FakeModels()

    monkeypatch.setattr(settings, "gemini_api_key", "mocked-key")
    monkeypatch.setattr(genai, "Client", FakeClient)

    reply = chat_order(
        auth_client,
        f"Hi my name is Gemini Mock Customer. Phone {phone}. "
        "1 x Traditional Black Forest for pickup tomorrow.",
    )
    assert reply["agent"] == "order_agent"
    assert reply["proposal_id"], reply["message"]
    assert reply["data"]["tool_calls"]
    assert reply["data"]["tool_calls"][0]["name"] == "create_order_proposal"
    with SessionLocal() as db:
        run = db.scalars(select(AgentRun).order_by(AgentRun.id.desc())).first()
        assert run is not None
        assert run.model == settings.gemini_model
        assert run.tool_calls

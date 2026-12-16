"""Failure probes for suspected business-logic gaps.

These are deliberately written to describe the *expected* product behaviour.
Run them against a fresh isolated database:

    .\\.venv\\Scripts\\python.exe -m pytest tests_isolated\\test_failure_probes.py -vv
"""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

TEST_ROOT = Path(tempfile.mkdtemp(prefix="dg_probes_"))
TEST_DB = TEST_ROOT / "test.db"
TEST_MEDIA = TEST_ROOT / "media"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["AUTO_SEED"] = "true"
os.environ["ADMIN_EMAIL"] = "owner@probes.test"
os.environ["ADMIN_PASSWORD"] = "probe-password"
os.environ["ADMIN_NAME"] = "Probe Owner"
os.environ["MEDIA_DIR"] = str(TEST_MEDIA)
os.environ["MEDIA_URL_PREFIX"] = "/backend/media"

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Order, OrderItem, Payment  # noqa: E402


@pytest.fixture(autouse=True)
def _offline_agent(monkeypatch):
    """Every probe exercises the deterministic path; never call a live model."""
    monkeypatch.setattr(settings, "gemini_api_key", None)


@pytest.fixture(scope="session")
def client():
    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.post(
            "/api/v1/auth/login",
            json={"email": "owner@probes.test", "password": "probe-password"},
        )
        assert response.status_code == 200, response.text
        yield test_client
    engine.dispose()
    shutil.rmtree(TEST_ROOT, ignore_errors=True)


def unique_slug() -> str:
    return f"probe-{uuid.uuid4().hex[:10]}"


def unique_phone() -> str:
    return f"9{uuid.uuid4().int % 1_000_000_000:09d}"


def make_product(client, price: int = 100, **overrides) -> dict:
    payload = {
        "slug": unique_slug(),
        "name": f"Probe Product {uuid.uuid4().hex[:6]}",
        "category": "cakes",
        "price": price,
        "unit": "Pc",
        "description": "Probe product",
        "isAvailable": True,
        "isFeatured": False,
        "sortOrder": 999,
    }
    payload.update(overrides)
    response = client.post("/api/v1/admin/products", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def make_order(client, slug: str, *, quantity: int = 1, **overrides) -> dict:
    payload = {
        "customer_name": "Probe Customer",
        "customer_phone": unique_phone(),
        "items": [{"product_id": slug, "quantity": quantity}],
        "delivery_type": "pickup",
    }
    payload.update(overrides)
    response = client.post("/api/v1/admin/orders", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------------------
# Probe 1: non-numeric phone should be rejected as a client error
# ---------------------------------------------------------------------------


def test_non_numeric_phone_is_rejected_with_4xx(client):
    response = client.post(
        "/api/v1/public/order-requests",
        json={
            "customer_name": "Bad Phone",
            "customer_phone": "abcdef",
            "items": [{"product_id": "cake-black-forest", "quantity": 1}],
            "delivery_type": "pickup",
        },
    )
    assert response.status_code in (400, 422), (
        f"Expected a validation error, got {response.status_code}: {response.text}"
    )


def test_non_numeric_phone_on_manual_order_is_rejected_with_4xx(client):
    response = client.post(
        "/api/v1/admin/orders",
        json={
            "customer_name": "Bad Phone",
            "customer_phone": "abcdef",
            "items": [{"product_id": "cake-black-forest", "quantity": 1}],
            "delivery_type": "pickup",
        },
    )
    assert response.status_code in (400, 422), (
        f"Expected a validation error, got {response.status_code}: {response.text}"
    )


# ---------------------------------------------------------------------------
# Probe 2: explicit nulls in a product PATCH should be rejected, not 500
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "field,value",
    [
        ("price", None),
        ("name", None),
        ("unit", None),
        ("description", None),
    ],
    ids=["price", "name", "unit", "description"],
)
def test_product_patch_explicit_null_is_4xx(client, field, value):
    product = make_product(client)
    response = client.patch(
        f"/api/v1/admin/products/{product['slug']}",
        json={field: value},
    )
    assert response.status_code in (400, 422), (
        f"PATCH {field}=null should be a validation error, got {response.status_code}: {response.text}"
    )


def test_product_patch_updates_availability_featured_and_sort_order(client):
    product = make_product(client, isAvailable=True, isFeatured=False, sortOrder=999)
    response = client.patch(
        f"/api/v1/admin/products/{product['slug']}",
        json={"isAvailable": False, "isFeatured": True, "sortOrder": 5},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["isAvailable"] is False, "PATCH isAvailable was silently ignored"
    assert updated["isFeatured"] is True, "PATCH isFeatured was silently ignored"
    assert updated["sortOrder"] == 5, "PATCH sortOrder was silently ignored"
    assert client.get(f"/api/v1/public/products/{product['slug']}").status_code == 404, (
        "Product marked unavailable is still visible in the public catalogue"
    )


# ---------------------------------------------------------------------------
# Probe 3: order items should retain their catalogue product link
# ---------------------------------------------------------------------------


def test_order_item_exposes_product_id(client):
    product = make_product(client)
    order = make_order(client, product["slug"], quantity=2)
    assert order["items"][0]["productId"] == product["slug"], (
        "Order item lost its catalogue productId; admin clients cannot link back to the product."
    )


def test_order_item_exposes_product_id_after_reload(client):
    product = make_product(client)
    order = make_order(client, product["slug"], quantity=1)
    detail = client.get(f"/api/v1/admin/orders/{order['id']}").json()
    assert detail["items"][0]["productId"] == product["slug"]


def test_order_item_exposes_product_id_in_order_list(client):
    product = make_product(client)
    order = make_order(client, product["slug"], quantity=1)
    listing = client.get("/api/v1/admin/orders").json()
    row = next(o for o in listing["orders"] if o["id"] == order["id"])
    assert row["items"][0]["productId"] == product["slug"], (
        "Order list lost its catalogue productId even though the detail endpoint may expose it."
    )


def test_custom_order_item_keeps_null_product_id(client):
    response = client.post(
        "/api/v1/admin/orders",
        json={
            "customer_name": "Custom Link",
            "customer_phone": unique_phone(),
            "items": [
                {
                    "quantity": 1,
                    "custom_name": "Owner Priced Tart",
                    "custom_unit": "Pc",
                    "custom_price": 250,
                }
            ],
            "delivery_type": "pickup",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["items"][0]["productId"] is None, (
        "Custom items must not be linked to a catalogue product."
    )


# ---------------------------------------------------------------------------
# Probe 4: payment cannot exceed the order total
# ---------------------------------------------------------------------------


def test_payment_cannot_exceed_order_total(client):
    product = make_product(client, price=100)
    order = make_order(client, product["slug"], quantity=1)
    assert order["total"] == 100
    response = client.post(
        f"/api/v1/admin/orders/{order['id']}/payments",
        json={"amount": 150, "method": "cash", "status": "paid"},
    )
    assert response.status_code in (400, 409, 422), (
        f"Overpayment of ₹150 against a ₹100 order was accepted with {response.status_code}: "
        f"{response.text}"
    )


def test_multiple_partial_payments_cannot_exceed_order_total(client):
    product = make_product(client, price=100)
    order = make_order(client, product["slug"], quantity=1)
    first = client.post(
        f"/api/v1/admin/orders/{order['id']}/payments",
        json={"amount": 60, "method": "cash", "status": "paid"},
    )
    assert first.status_code == 201, first.text
    second = client.post(
        f"/api/v1/admin/orders/{order['id']}/payments",
        json={"amount": 60, "method": "cash", "status": "paid"},
    )
    assert second.status_code in (400, 409, 422), (
        f"Partial payments of ₹60 + ₹60 against a ₹100 order were accepted with "
        f"{second.status_code}: {second.text}"
    )
    detail = client.get(f"/api/v1/admin/orders/{order['id']}").json()
    assert detail["paidAmount"] == 60, (
        f"Only the first ₹60 payment should remain recorded, got ₹{detail['paidAmount']}."
    )


def test_pending_payment_does_not_count_toward_paid_amount(client):
    product = make_product(client, price=100)
    order = make_order(client, product["slug"], quantity=1)
    pending = client.post(
        f"/api/v1/admin/orders/{order['id']}/payments",
        json={"amount": 100, "method": "upi", "status": "pending"},
    )
    assert pending.status_code == 201, pending.text
    paid = client.post(
        f"/api/v1/admin/orders/{order['id']}/payments",
        json={"amount": 100, "method": "upi", "status": "paid"},
    )
    assert paid.status_code == 201, (
        f"A pending payment must not consume the order balance or block a real payment: "
        f"{paid.status_code}: {paid.text}"
    )
    detail = client.get(f"/api/v1/admin/orders/{order['id']}").json()
    assert detail["paidAmount"] == 100, (
        f"Pending payments must not count as collected; paidAmount was ₹{detail['paidAmount']}."
    )
    assert detail["balance"] == 0


# ---------------------------------------------------------------------------
# Probe 5: cancelled orders should not inflate collected revenue
# ---------------------------------------------------------------------------


def test_cancelled_order_payment_not_counted_as_collected_revenue(client):
    before = client.get("/api/v1/admin/dashboard/summary").json()
    product = make_product(client, price=100)
    order = make_order(client, product["slug"], quantity=1)
    paid = client.post(
        f"/api/v1/admin/orders/{order['id']}/payments",
        json={"amount": 100, "method": "cash", "status": "paid"},
    )
    assert paid.status_code == 201, paid.text
    mid = client.get("/api/v1/admin/dashboard/summary").json()
    assert mid["collectedRevenue"] - before["collectedRevenue"] == 100

    cancelled = client.post(
        f"/api/v1/admin/orders/{order['id']}/status",
        json={"status": "cancelled"},
    )
    assert cancelled.status_code == 200, cancelled.text
    after = client.get("/api/v1/admin/dashboard/summary").json()
    assert after["collectedRevenue"] == mid["collectedRevenue"], (
        "Collected revenue still includes a payment attached to a cancelled order."
    )
    assert after["bookedValue"] - before["bookedValue"] == 0
    assert after["outstanding"] - before["outstanding"] == 0


# ---------------------------------------------------------------------------
# Probe 6: delivery orders should require an address
# ---------------------------------------------------------------------------


def test_delivery_order_requires_address(client):
    response = client.post(
        "/api/v1/public/order-requests",
        json={
            "customer_name": "No Address",
            "customer_phone": unique_phone(),
            "items": [{"product_id": "cake-black-forest", "quantity": 1}],
            "delivery_type": "delivery",
        },
    )
    assert response.status_code in (400, 422), (
        f"A delivery order without an address was accepted with {response.status_code}: {response.text}"
    )


# ---------------------------------------------------------------------------
# Probe 7: uploads must verify actual image bytes, not just the declared MIME
# ---------------------------------------------------------------------------


def test_image_upload_rejects_spoofed_content_type(client):
    product = make_product(client)
    response = client.post(
        f"/api/v1/admin/products/{product['slug']}/image",
        files={"file": ("fake.png", b"this is not a png", "image/png")},
    )
    assert response.status_code in (400, 415), (
        f"A non-image payload declared as image/png was accepted with {response.status_code}."
    )


# ---------------------------------------------------------------------------
# Probe 8: approving a proposal must not silently apply a different price
# ---------------------------------------------------------------------------


def test_approval_detects_price_change_since_proposal(client):
    product = make_product(client, price=100, name=f"Stale Price Cake {uuid.uuid4().hex[:6]}")
    message = (
        f"Hi my name is Stale Customer. Phone {unique_phone()}. "
        f"1 x {product['name']} for pickup tomorrow."
    )
    reply = client.post(
        "/api/v1/admin/assistant/chat", json={"message": message, "mode": "orders"}
    ).json()
    proposal_id = reply["proposal_id"]
    assert proposal_id

    detail = client.get(f"/api/v1/admin/proposals/{proposal_id}").json()
    approved_total_label = "₹100"
    assert approved_total_label in detail["summary"], detail["summary"]

    client.patch(f"/api/v1/admin/products/{product['slug']}", json={"price": 200})
    approval = client.post(f"/api/v1/admin/proposals/{proposal_id}/approve")
    assert approval.status_code in (409, 422), (
        "Proposal was approved even though the catalogue price changed after the owner "
        f"reviewed it. Approval returned {approval.status_code}: {approval.text}"
    )


# ---------------------------------------------------------------------------
# Probe 9: proposals must be grounded in real catalogue products
# ---------------------------------------------------------------------------


def test_proposal_rejects_unknown_catalogue_product(client):
    from app.agents.order_tools import OrderToolbox
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        toolbox = OrderToolbox(db=db)
        response = toolbox.build().execute(
            "create_order_proposal",
            {
                "customer_name": "Hallucination Customer",
                "customer_phone": unique_phone(),
                "items": [{"product_id": "invented-cake-xyz", "quantity": 1}],
            },
        )
    assert response.get("proposal_id") in (None, 0, ""), (
        "A proposal was created for a product that does not exist in the catalogue."
    )


# ---------------------------------------------------------------------------
# Probe 10: refunds should reduce net collected revenue
# ---------------------------------------------------------------------------


def test_refund_payment_reduces_collected_revenue(client):
    before = client.get("/api/v1/admin/dashboard/summary").json()
    product = make_product(client, price=100)
    order = make_order(client, product["slug"], quantity=1)
    paid = client.post(
        f"/api/v1/admin/orders/{order['id']}/payments",
        json={"amount": 100, "method": "cash", "status": "paid"},
    )
    assert paid.status_code == 201, paid.text
    refund = client.post(
        f"/api/v1/admin/orders/{order['id']}/payments",
        json={"amount": 100, "method": "cash", "status": "refunded"},
    )
    assert refund.status_code == 201, refund.text
    after = client.get("/api/v1/admin/dashboard/summary").json()
    assert after["collectedRevenue"] - before["collectedRevenue"] == 0, (
        "A ₹100 payment followed by a ₹100 refund still reports ₹100 collected."
    )


# ---------------------------------------------------------------------------
# Probe 11: historical order customer name should not mutate
# ---------------------------------------------------------------------------


def test_historical_order_keeps_customer_name(client):
    product = make_product(client, price=100)
    phone = unique_phone()
    first = make_order(
        client,
        product["slug"],
        customer_name="Asha",
        customer_phone=phone,
    )
    assert first["customer"]["name"] == "Asha"
    make_order(
        client,
        product["slug"],
        customer_name="Asha Sharma",
        customer_phone=phone,
    )
    detail = client.get(f"/api/v1/admin/orders/{first['id']}").json()
    assert detail["customer"]["name"] == "Asha", (
        "A later order changed the customer name shown on an earlier historical order."
    )


# ---------------------------------------------------------------------------
# Probe 12: past delivery dates should be rejected
# ---------------------------------------------------------------------------


def test_past_delivery_date_is_rejected(client):
    from datetime import datetime, timedelta, timezone

    product = make_product(client, price=100)
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    response = client.post(
        "/api/v1/admin/orders",
        json={
            "customer_name": "Past Date Customer",
            "customer_phone": unique_phone(),
            "items": [{"product_id": product["slug"], "quantity": 1}],
            "delivery_type": "delivery",
            "delivery_address": "1 Test Street",
            "delivery_date": yesterday,
        },
    )
    assert response.status_code in (400, 422), (
        f"An order with a delivery date in the past was accepted with {response.status_code}."
    )


# ---------------------------------------------------------------------------
# Probe 13: the deterministic parser should accept international names
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["José", "R2D2", "A. K. Sharma"])
def test_deterministic_parser_accepts_common_name_variants(client, name):
    message = (
        f"Hi my name is {name}. Phone {unique_phone()}. "
        "1 x Traditional Black Forest for pickup tomorrow."
    )
    reply = client.post(
        "/api/v1/admin/assistant/chat", json={"message": message, "mode": "orders"}
    ).json()
    assert reply["proposal_id"], (
        f"Parser failed to recognise the customer name {name!r}: {reply['message']}"
    )
    proposal = client.get(
        f"/api/v1/admin/proposals/{reply['proposal_id']}"
    ).json()
    assert proposal["payload"]["customer_name"] == name


# ---------------------------------------------------------------------------
# Probe 14: multi-item messages on one line must not lose items
# ---------------------------------------------------------------------------


def test_deterministic_parser_handles_multiple_products_on_one_line(client):
    message = (
        f"Hi my name is Multi Customer. Phone {unique_phone()}. "
        "1 x Traditional Black Forest and 2 x Chocolate Chip Cookie for pickup tomorrow."
    )
    reply = client.post(
        "/api/v1/admin/assistant/chat", json={"message": message, "mode": "orders"}
    ).json()
    assert reply["proposal_id"], reply["message"]
    proposal = client.get(
        f"/api/v1/admin/proposals/{reply['proposal_id']}"
    ).json()
    product_ids = {item.get("product_id") for item in proposal["payload"]["items"]}
    assert product_ids == {"cake-black-forest", "cookie-choc-chip"}, (
        f"Parser lost items from a single-line multi-item message: {product_ids}"
    )


def test_deterministic_parser_accumulates_repeated_product_lines(client):
    message = (
        f"Hi my name is Repeat Customer. Phone {unique_phone()}. "
        "1 x Traditional Black Forest\n1 x Traditional Black Forest\nPickup tomorrow."
    )
    reply = client.post(
        "/api/v1/admin/assistant/chat", json={"message": message, "mode": "orders"}
    ).json()
    assert reply["proposal_id"], reply["message"]
    proposal = client.get(
        f"/api/v1/admin/proposals/{reply['proposal_id']}"
    ).json()
    quantity = sum(
        item["quantity"]
        for item in proposal["payload"]["items"]
        if item.get("product_id") == "cake-black-forest"
    )
    assert quantity == 2, f"Parser collapsed repeated lines into quantity {quantity}"

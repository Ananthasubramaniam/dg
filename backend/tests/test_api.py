import os
from pathlib import Path

import pytest


TEST_DB = Path(__file__).parent / "test_dg.db"
if TEST_DB.exists():
    TEST_DB.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["AUTO_SEED"] = "true"
os.environ["ADMIN_EMAIL"] = "owner@test.local"
os.environ["ADMIN_PASSWORD"] = "test-password"
os.environ["MEDIA_DIR"] = str(Path(__file__).parent / "media")

from fastapi.testclient import TestClient  # noqa: E402

from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client
    engine.dispose()
    if TEST_DB.exists():
        TEST_DB.unlink(missing_ok=True)
        for suffix in ("-shm", "-wal"):
            Path(str(TEST_DB) + suffix).unlink(missing_ok=True)


@pytest.fixture(scope="module")
def logged_in(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@test.local", "password": "test-password"},
    )
    assert response.status_code == 200, response.text
    return client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_catalogue_is_seeded(client):
    response = client.get("/api/v1/public/catalogue")
    assert response.status_code == 200
    data = response.json()
    assert len(data["categories"]) == 10
    assert len(data["products"]) == 63
    first = data["products"][0]
    assert first["image"].startswith("/images/")
    assert isinstance(first["price"], int)


def test_admin_requires_auth(client):
    assert client.get("/api/v1/admin/products").status_code == 401


def test_admin_can_update_price(logged_in):
    before = logged_in.get("/api/v1/public/catalogue").json()["products"]
    target = next(p for p in before if p["slug"] == "cookie-choc-chip")
    response = logged_in.patch(
        "/api/v1/admin/products/cookie-choc-chip",
        json={"price": target["price"] + 5},
    )
    assert response.status_code == 200, response.text
    assert response.json()["price"] == target["price"] + 5

    after = logged_in.get("/api/v1/public/catalogue").json()["products"]
    assert next(p for p in after if p["slug"] == "cookie-choc-chip")["price"] == target["price"] + 5


def test_agent_creates_proposal_and_owner_approves(logged_in):
    response = logged_in.post(
        "/api/v1/admin/assistant/chat",
        json={
            "mode": "orders",
            "message": (
                "Hi my name is Asha. Phone 9876543210. "
                "2 x Traditional Black Forest for pickup tomorrow. "
                "Address: 12 Baner Road."
            ),
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["agent"] == "order_agent"
    assert data["proposal_id"], data
    proposal_id = data["proposal_id"]

    proposals = logged_in.get("/api/v1/admin/proposals").json()
    assert any(p["id"] == proposal_id for p in proposals)

    approved = logged_in.post(f"/api/v1/admin/proposals/{proposal_id}/approve")
    assert approved.status_code == 200, approved.text
    order = approved.json()
    assert order["status"] == "confirmed"
    assert order["customer"]["name"] == "Asha"
    assert order["customer"]["phone"] == "+919876543210"
    assert order["items"][0]["quantity"] == 2
    assert order["total"] == 1100


def test_agent_retrieves_orders_by_customer_and_status(logged_in):
    created = logged_in.post(
        "/api/v1/admin/orders",
        json={
            "customer_name": "Retrieval Tester",
            "customer_phone": "9876500011",
            "items": [{"product_id": "cookie-choc-chip", "quantity": 1}],
            "delivery_type": "pickup",
        },
    )
    assert created.status_code == 201, created.text
    order = created.json()

    reply = logged_in.post(
        "/api/v1/admin/assistant/chat",
        json={"mode": "orders", "message": "Find Retrieval Tester's orders"},
    )
    assert reply.status_code == 200, reply.text
    data = reply.json()
    assert data["agent"] == "order_agent"
    assert data["data"]["tool_calls"][0]["name"] == "find_orders"
    assert any(o["id"] == order["id"] for o in data["data"]["orders"])
    assert all(o["customer"]["name"] == "Retrieval Tester" for o in data["data"]["orders"])
    assert "Retrieval Tester" in data["message"]

    pending = logged_in.post(
        "/api/v1/admin/assistant/chat",
        json={"mode": "orders", "message": "Show pending orders"},
    ).json()
    assert pending["data"]["tool_calls"][0]["name"] == "find_orders"
    assert all(o["status"] == "pending_confirmation" for o in pending["data"]["orders"])
    assert any(o["id"] == order["id"] for o in pending["data"]["orders"])

    completed = logged_in.post(
        "/api/v1/admin/assistant/chat",
        json={"mode": "orders", "message": "Show completed orders"},
    ).json()
    assert completed["data"]["tool_calls"][0]["name"] == "find_orders"
    assert completed["data"]["count"] == 0
    assert "no orders" in completed["message"].lower()


def test_business_agent_is_grounded(logged_in):
    response = logged_in.post(
        "/api/v1/admin/assistant/chat",
        json={"mode": "business", "message": "Show me the revenue summary"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["agent"] == "business_agent"
    assert "Booked order value" in data["message"]


def test_dashboard_overview_returns_live_activity(logged_in):
    response = logged_in.get("/api/v1/admin/dashboard/overview")
    assert response.status_code == 200, response.text
    data = response.json()

    summary = data["summary"]
    assert summary["totalOrders"] >= 1
    assert isinstance(summary["popularProducts"], list)
    assert isinstance(data["recentOrders"], list) and data["recentOrders"]
    assert isinstance(data["businessActivity"], list) and data["businessActivity"]
    assert data["generatedAt"]


def test_business_insights_return_real_buckets(logged_in):
    response = logged_in.get("/api/v1/admin/insights")
    assert response.status_code == 200, response.text
    data = response.json()

    assert len(data["dailyRevenue"]) == 7
    assert all(value["bookedValue"] >= 0 for value in data["dailyRevenue"])
    assert isinstance(data["statusBreakdown"], list)
    assert isinstance(data["popularProducts"], list)


def test_marketing_preview_is_grounded_in_catalogue(logged_in):
    response = logged_in.post(
        "/api/v1/admin/marketing/generate",
        json={
            "productIds": ["cake-black-forest"],
            "platform": "instagram",
            "tone": "warm",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["generatedBy"] == "deterministic-template"
    assert data["productNames"] == ["Traditional Black Forest"]
    assert "Traditional Black Forest" in data["body"]
    assert "550" in data["body"]
    assert "not an autonomous LLM" in data["disclaimer"]

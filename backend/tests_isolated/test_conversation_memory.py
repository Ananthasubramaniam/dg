"""Conversation memory regression tests.

Run in its own process:

    .venv/Scripts/python.exe -m pytest tests_isolated/test_conversation_memory.py -vv
"""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

TEST_ROOT = Path(tempfile.mkdtemp(prefix="dg_conv_"))
TEST_DB = TEST_ROOT / "test.db"
TEST_MEDIA = TEST_ROOT / "media"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["AUTO_SEED"] = "true"
os.environ["ADMIN_EMAIL"] = "owner@conv.test"
os.environ["ADMIN_PASSWORD"] = "conv-password"
os.environ["ADMIN_NAME"] = "Conversation Owner"
os.environ["MEDIA_DIR"] = str(TEST_MEDIA)
os.environ["MEDIA_URL_PREFIX"] = "/backend/media"

from fastapi.testclient import TestClient  # noqa: E402

from app.agents.orchestrator import orchestrator  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import OrderConversation, PendingAction  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.post(
            "/api/v1/auth/login",
            json={"email": "owner@conv.test", "password": "conv-password"},
        )
        assert response.status_code == 200, response.text
        yield test_client
    engine.dispose()
    shutil.rmtree(TEST_ROOT, ignore_errors=True)


@pytest.fixture(autouse=True)
def _offline_agent(monkeypatch):
    """Run the deterministic path unless a test opts into a mocked Gemini client."""
    monkeypatch.setattr(settings, "gemini_api_key", None)


def expect(response, status=200):
    assert response.status_code == status, f"{response.request.method} {response.request.url}: {response.text}"
    return response


def unique_phone() -> str:
    return f"9{uuid.uuid4().int % 1_000_000_000:09d}"


def chat(client, message: str, conversation_id: str | None = None, mode: str = "orders") -> dict:
    payload = {"message": message, "mode": mode}
    if conversation_id:
        payload["conversation_id"] = conversation_id
    return expect(client.post("/api/v1/admin/assistant/chat", json=payload)).json()


def test_state_persists_across_turns_name_phone_then_items(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    first = chat(client, f"Hi my name is Asha. Phone {unique_phone()}.", cid)
    assert first["proposal_id"] is None
    assert "items" in (first.get("data") or {}).get("missingFields", [])

    second = chat(client, "1 x Traditional Black Forest for pickup tomorrow.", cid)
    assert second["proposal_id"], second["message"]
    detail = expect(client.get(f"/api/v1/admin/proposals/{second['proposal_id']}")).json()
    assert detail["payload"]["customer_name"] == "Asha"
    assert detail["payload"]["items"][0]["product_id"] == "cake-black-forest"
    assert detail["payload"]["items"][0]["quantity"] == 1


def test_state_persists_items_first_then_identity(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    first = chat(client, "I want 2 x Traditional Black Forest for pickup tomorrow.", cid)
    assert first["proposal_id"] is None
    missing = (first.get("data") or {}).get("missingFields", [])
    assert "customer_name" in missing or "customer_phone" in missing

    phone = unique_phone()
    second = chat(client, f"My name is Riya. Phone {phone}.", cid)
    assert second["proposal_id"], second["message"]
    detail = expect(client.get(f"/api/v1/admin/proposals/{second['proposal_id']}")).json()
    assert detail["payload"]["customer_name"] == "Riya"
    assert detail["payload"]["customer_phone"] == phone
    assert detail["payload"]["items"][0]["quantity"] == 2


def test_delivery_details_are_not_overwritten_by_absent_values(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    first = chat(
        client,
        "Hi my name is Delivery User. I want 1 x Traditional Black Forest for delivery tomorrow. Address: 12 MG Road, Pune",
        cid,
    )
    assert first["proposal_id"] is None
    second = chat(client, f"Phone {unique_phone()}", cid)
    assert second["proposal_id"], second["message"]
    detail = expect(client.get(f"/api/v1/admin/proposals/{second['proposal_id']}")).json()
    assert detail["payload"]["delivery_type"] == "delivery"
    assert detail["payload"]["delivery_address"] == "12 MG Road, Pune"
    assert detail["payload"]["delivery_date"] is not None


def test_missing_fields_only_reports_genuinely_missing(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    reply = chat(client, f"Hi my name is Partial User. Phone {unique_phone()}.", cid)
    missing = (reply.get("data") or {}).get("missingFields", [])
    assert set(missing) == {"items", "delivery_type"}
    assert "name" not in reply["message"].lower()
    assert "phone" not in reply["message"].lower()


def test_three_message_partial_order_preserves_quantity_identity_and_date(client, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    phone = "1234567891"

    first = chat(client, "Name: Sample, two black forest cakes are required by tomorrow.", cid)
    assert first["proposal_id"] is None
    first_data = first.get("data") or {}
    assert first_data["draft"]["customer_name"] == "Sample"
    assert first_data["draft"]["items"] == [{"product_id": "cake-black-forest", "quantity": 2}]
    assert first_data["draft"]["delivery_date"] is not None
    assert "customer_name" not in first_data["missingFields"]
    assert "items" not in first_data["missingFields"]
    assert "customer_phone" in first_data["missingFields"]
    assert "name" not in first["message"].lower()

    second = chat(client, "Traditional Black Forest cake, 550 rs.", cid)
    assert second["proposal_id"] is None
    second_data = second.get("data") or {}
    assert second_data["draft"]["items"] == [{"product_id": "cake-black-forest", "quantity": 2}]
    assert second_data["draft"]["customer_name"] == "Sample"
    assert "name" not in second["message"].lower()
    assert "items" not in (second_data.get("missingFields") or [])

    third = chat(client, f"Name is Sample, phone no is {phone}.", cid)
    assert third["proposal_id"] is None
    third_data = third.get("data") or {}
    assert third_data["draft"]["customer_name"] == "Sample"
    assert third_data["draft"]["customer_phone"] == phone
    assert third_data["draft"]["items"] == [{"product_id": "cake-black-forest", "quantity": 2}]
    assert third_data["missingFields"] == ["delivery_type"]
    assert "name" not in third["message"].lower()
    assert "phone" not in third["message"].lower()
    assert "pickup" in third["message"].lower() and "delivery" in third["message"].lower()

    before = expect(client.get("/api/v1/admin/proposals?status=all")).json()
    assert not [p for p in before if (p.get("payload") or {}).get("customer_phone") == phone]

    final = chat(client, "Pickup", cid)
    assert final["proposal_id"], final["message"]
    retried = chat(client, "Pickup", cid)
    assert retried["proposal_id"] == final["proposal_id"]
    detail = expect(client.get(f"/api/v1/admin/proposals/{final['proposal_id']}")).json()
    payload = detail["payload"]
    assert payload["customer_name"] == "Sample"
    assert payload["customer_phone"] == phone
    assert payload["delivery_type"] == "pickup"
    assert payload["delivery_address"] is None
    assert len(payload["items"]) == 1
    assert payload["items"][0]["product_id"] == "cake-black-forest"
    assert payload["items"][0]["quantity"] == 2
    expected_date = (datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(days=1)).date().isoformat()
    assert payload["delivery_date"][:10] == expected_date
    assert "2 × Traditional Black Forest (₹1100)" in detail["summary"]

    pending = expect(client.get("/api/v1/admin/proposals?status=pending")).json()
    matching = [p for p in pending if (p.get("payload") or {}).get("customer_phone") == phone]
    assert len(matching) == 1
    with SessionLocal() as db:
        actions = db.scalars(
            select(PendingAction).where(PendingAction.payload["customer_phone"].as_string() == phone)
        ).all()
        assert len(actions) == 1


def test_retry_does_not_create_duplicate_proposal(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    phone = unique_phone()
    msg = f"Hi my name is Retry User. Phone {phone}. 1 x Traditional Black Forest for pickup tomorrow."
    first = chat(client, msg, cid)
    second = chat(client, msg, cid)
    assert first["proposal_id"]
    assert second["proposal_id"] == first["proposal_id"]
    with SessionLocal() as db:
        count = len(db.scalars(select(PendingAction).where(PendingAction.idempotency_key.like(f"order:%"))).all())
        conversation = db.scalar(select(OrderConversation).where(OrderConversation.conversation_id == cid))
        assert conversation is not None
        assert conversation.proposal_id == first["proposal_id"]
    proposals = expect(client.get("/api/v1/admin/proposals?status=all")).json()
    matching = [p for p in proposals if p["payload"].get("customer_phone") == phone]
    assert len(matching) == 1


def test_different_conversations_create_separate_proposals(client):
    phone = unique_phone()
    msg = f"Hi my name is Split User. Phone {phone}. 1 x Traditional Black Forest for pickup tomorrow."
    a = chat(client, msg, f"conv-{uuid.uuid4().hex[:10]}")
    b = chat(client, msg, f"conv-{uuid.uuid4().hex[:10]}")
    assert a["proposal_id"]
    assert b["proposal_id"]
    assert a["proposal_id"] != b["proposal_id"]


def test_conversation_endpoint_restores_transcript_after_refresh(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    chat(client, f"Hi my name is Refresh User. Phone {unique_phone()}.", cid)
    chat(client, "1 x Traditional Black Forest for pickup tomorrow.", cid)
    restored = expect(client.get(f"/api/v1/admin/assistant/conversations/{cid}")).json()
    assert restored["conversationId"] == cid
    assert restored["status"] in {"proposed", "collecting"}
    assert len(restored["messages"]) >= 4
    assert restored["draft"]["customer_name"] == "Refresh User"
    assert restored["proposalId"]


def test_unknown_conversation_returns_404(client):
    response = client.get("/api/v1/admin/assistant/conversations/conv-does-not-exist")
    assert response.status_code == 404


def test_deterministic_fallback_merges_partial_messages(client, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    first = chat(client, "Hi my name is Fallback Merge. 1 x Traditional Black Forest for pickup tomorrow.", cid)
    assert first["proposal_id"] is None
    second = chat(client, f"Phone {unique_phone()}", cid)
    assert second["proposal_id"], second["message"]
    detail = expect(client.get(f"/api/v1/admin/proposals/{second['proposal_id']}")).json()
    assert detail["payload"]["customer_name"] == "Fallback Merge"
    assert detail["payload"]["items"][0]["product_id"] == "cake-black-forest"


def test_gemini_mocked_partial_turns_merge_and_do_not_duplicate(client, monkeypatch):
    import google.genai as genai
    from google.genai import types

    phone = unique_phone()

    state = {"calls": 0}

    class FakeModels:
        def generate_content(self, **_kwargs):
            state["calls"] += 1
            call_n = state["calls"]
            if call_n == 1:
                call = type("Call", (), {"name": "create_order_proposal", "args": {
                    "customer_name": "Gemini Merge",
                    "items": [{"product_id": "cake-black-forest", "quantity": 1}],
                    "delivery_type": "pickup",
                }})()
                return type("Resp", (), {
                    "function_calls": [call],
                    "text": "",
                    "candidates": [types.Candidate(content=types.Content(role="model", parts=[types.Part(text="")]))],
                })()
            if call_n == 2:
                return type("Resp", (), {"function_calls": [], "text": "Need phone.", "candidates": []})()
            if call_n == 3:
                call = type("Call", (), {"name": "create_order_proposal", "args": {
                    "customer_phone": phone,
                }})()
                return type("Resp", (), {
                    "function_calls": [call],
                    "text": "",
                    "candidates": [types.Candidate(content=types.Content(role="model", parts=[types.Part(text="")]))],
                })()
            return type("Resp", (), {"function_calls": [], "text": "Proposal ready.", "candidates": []})()

    class FakeClient:
        def __init__(self, api_key=None, **_kwargs):
            self.models = FakeModels()

    monkeypatch.setattr(settings, "gemini_api_key", "mocked-key")
    monkeypatch.setattr(genai, "Client", FakeClient)

    cid = f"conv-{uuid.uuid4().hex[:10]}"
    first = chat(client, "Hi my name is Gemini Merge. 1 x Traditional Black Forest for pickup tomorrow.", cid)
    assert first["proposal_id"] is None
    second = chat(client, f"Phone {phone}", cid)
    assert second["proposal_id"], second["message"]

    detail = expect(client.get(f"/api/v1/admin/proposals/{second['proposal_id']}")).json()
    assert detail["payload"]["customer_name"] == "Gemini Merge"
    assert detail["payload"]["customer_phone"] == phone
    assert detail["payload"]["items"][0]["product_id"] == "cake-black-forest"

    proposals = expect(client.get("/api/v1/admin/proposals?status=all")).json()
    matching = [p for p in proposals if p["payload"].get("customer_phone") == phone and p["payload"].get("customer_name") == "Gemini Merge"]
    assert len(matching) == 1


def test_approved_conversation_requires_new_conversation(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    phone = unique_phone()
    reply = chat(client, f"Hi my name is Approved User. Phone {phone}. 1 x Traditional Black Forest for pickup tomorrow.", cid)
    assert reply["proposal_id"]
    order = expect(client.post(f"/api/v1/admin/proposals/{reply['proposal_id']}/approve")).json()
    assert order["orderNumber"]

    followup = chat(client, "1 x Chocolate Chip Cookie also", cid)
    assert "new conversation" in followup["message"].lower()
    assert followup["proposal_id"] == reply["proposal_id"]
    with SessionLocal() as db:
        actions = db.scalars(select(PendingAction).where(PendingAction.payload["customer_phone"].as_string() == phone)).all()
        assert len(actions) == 1


def test_proposal_edit_then_approve_still_works(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    phone = unique_phone()
    reply = chat(client, f"Hi my name is Edit User. Phone {phone}. 1 x Traditional Black Forest for pickup tomorrow.", cid)
    proposal_id = reply["proposal_id"]
    assert proposal_id
    detail = expect(client.get(f"/api/v1/admin/proposals/{proposal_id}")).json()
    payload = dict(detail["payload"])
    payload["items"] = [{"product_id": "cake-black-forest", "quantity": 3}]
    expect(client.patch(f"/api/v1/admin/proposals/{proposal_id}", json={"payload": payload, "summary": "Edited"}))
    approved = expect(client.post(f"/api/v1/admin/proposals/{proposal_id}/approve")).json()
    assert approved["items"][0]["quantity"] == 3

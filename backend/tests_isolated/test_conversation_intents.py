"""Conversation-intent regression tests for the Dessert Groove assistant.

Run in its own process:

    .venv/Scripts/python.exe -m pytest tests_isolated/test_conversation_intents.py -vv

The tests force the deterministic fallback so they do not depend on a live
Gemini key or network access.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest

TEST_ROOT = Path(tempfile.mkdtemp(prefix="dg_intents_"))
TEST_DB = TEST_ROOT / "test.db"
TEST_MEDIA = TEST_ROOT / "media"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["AUTO_SEED"] = "true"
os.environ["ADMIN_EMAIL"] = "owner@intents.test"
os.environ["ADMIN_PASSWORD"] = "intents-password"
os.environ["ADMIN_NAME"] = "Intents Owner"
os.environ["MEDIA_DIR"] = str(TEST_MEDIA)
os.environ["MEDIA_URL_PREFIX"] = "/backend/media"

from fastapi.testclient import TestClient  # noqa: E402
from google.genai import types  # noqa: E402

from app.agents.orchestrator import AgentOrchestrator  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.post(
            "/api/v1/auth/login",
            json={"email": "owner@intents.test", "password": "intents-password"},
        )
        assert response.status_code == 200, response.text
        yield test_client
    engine.dispose()
    shutil.rmtree(TEST_ROOT, ignore_errors=True)


@pytest.fixture(autouse=True)
def deterministic(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", None)


def expect(response, status=200):
    assert response.status_code == status, f"{response.request.method} {response.request.url}: {response.text}"
    return response


def unique_phone() -> str:
    return f"9{uuid.uuid4().int % 1_000_000_000:09d}"


def chat(client, message: str, conversation_id: str) -> dict:
    return expect(
        client.post(
            "/api/v1/admin/assistant/chat",
            json={"message": message, "conversation_id": conversation_id, "mode": "auto"},
        )
    ).json()


def assert_no_checklist(message: str) -> None:
    lower = message.lower()
    assert "i need a little more information" not in lower
    assert "what is the customer's name?" not in lower
    assert "which catalogue products and quantities should i add?" not in lower
    assert lower.count("?") <= 2, message


def test_greeting_does_not_start_order_intake(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    reply = chat(client, "Hi", cid)
    assert reply["proposal_id"] is None
    assert reply["agent"] == "order_agent"
    assert_no_checklist(reply["message"])
    assert (reply.get("data") or {}).get("missingFields") == []


def test_ambiguous_follow_up_does_not_emit_checklist(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    chat(client, "Hi", cid)
    reply = chat(client, "what is fine", cid)
    assert reply["proposal_id"] is None
    assert_no_checklist(reply["message"])
    assert "not sure what you mean" in reply["message"].lower()


def test_catalogue_question_answers_with_products_and_prices(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    reply = chat(client, "What cakes do you have?", cid)
    assert reply["proposal_id"] is None
    assert "black forest" in reply["message"].lower()
    assert "₹" in reply["message"]
    assert (reply.get("data") or {}).get("draft") == {}


def test_product_info_request_stays_catalogue(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    reply = chat(client, "Tell me about black forest", cid)
    assert reply["proposal_id"] is None
    assert "black forest" in reply["message"].lower()
    assert (reply.get("data") or {}).get("draft") == {}


def test_new_order_asks_one_question_at_a_time(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    reply = chat(client, "I want a black forest cake", cid)
    assert reply["proposal_id"] is None
    assert_no_checklist(reply["message"])
    assert reply["message"].strip().endswith("?")
    assert reply["message"].count("?") == 1
    draft = (reply.get("data") or {}).get("draft") or {}
    assert draft["items"][0]["product_id"] == "cake-black-forest"


def test_contextual_replies_fill_the_draft_then_create_proposal(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    phone = unique_phone()

    first = chat(client, "I want a black forest cake", cid)
    assert "name" in first["message"].lower()

    second = chat(client, "Asha", cid)
    assert "phone" in second["message"].lower()
    assert ((second.get("data") or {}).get("draft") or {})["customer_name"] == "Asha"

    third = chat(client, phone, cid)
    assert "pickup" in third["message"].lower() or "delivery" in third["message"].lower()

    fourth = chat(client, "pickup tomorrow", cid)
    assert fourth["proposal_id"], fourth["message"]
    assert_no_checklist(fourth["message"])

    proposal = expect(client.get(f"/api/v1/admin/proposals/{fourth['proposal_id']}")).json()
    payload = proposal["payload"]
    assert payload["customer_name"] == "Asha"
    assert payload["customer_phone"] == phone
    assert payload["delivery_type"] == "pickup"
    assert payload["delivery_date"]
    assert payload["items"][0]["product_id"] == "cake-black-forest"


def test_quantity_correction_updates_existing_draft(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    chat(client, "I want a black forest cake", cid)
    reply = chat(client, "change it to 2", cid)
    draft = (reply.get("data") or {}).get("draft") or {}
    assert draft["items"][0]["quantity"] == 2
    assert_no_checklist(reply["message"])


def test_weight_reply_is_applied_to_the_existing_draft(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    chat(client, "I want a black forest cake", cid)
    reply = chat(client, "1 kg", cid)
    draft = (reply.get("data") or {}).get("draft") or {}
    assert "1 kg" in (draft["items"][0].get("customizations") or "").lower()
    assert_no_checklist(reply["message"])


def test_order_status_question_does_not_restart_intake(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    reply = chat(client, "what is my order", cid)
    assert reply["proposal_id"] is None
    assert_no_checklist(reply["message"])
    assert "order" in reply["message"].lower()


def test_cancellation_clears_the_current_draft(client):
    cid = f"conv-{uuid.uuid4().hex[:10]}"
    chat(client, "I want a black forest cake", cid)
    reply = chat(client, "cancel my order", cid)
    assert reply["proposal_id"] is None
    assert "cancel" in reply["message"].lower()
    assert ((reply.get("data") or {}).get("draft") or {}) == {}


def test_gemini_contents_keep_chronological_roles_without_duplicates():
    messages = [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hello, how can I help?"},
        {"role": "user", "content": "I want a black forest cake"},
    ]
    contents = AgentOrchestrator._gemini_contents(types, messages, "I want a black forest cake")
    assert [content.role for content in contents] == ["user", "model", "user"]
    assert [content.parts[0].text for content in contents] == [
        "Hi",
        "Hello, how can I help?",
        "I want a black forest cake",
    ]


def test_gemini_contents_work_when_current_message_is_not_stored_yet():
    messages = [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hello, how can I help?"},
    ]
    contents = AgentOrchestrator._gemini_contents(types, messages, "I want a cake")
    assert [content.role for content in contents] == ["user", "model", "user"]
    assert contents[-1].parts[0].text == "I want a cake"

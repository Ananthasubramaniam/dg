from __future__ import annotations

import hashlib
import re
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import normalise_phone
from app.models import OrderConversation, PendingAction, Product, utcnow
from app.schemas import PublicOrderRequest
from app.services.orders import get_order, order_to_out

DRAFT_FIELDS = (
    "customer_name",
    "customer_phone",
    "items",
    "delivery_type",
    "delivery_date",
    "delivery_address",
    "notes",
)
MAX_MESSAGES = 40


def _normalise_delivery_type(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    lowered = value.strip().lower()
    if lowered in {"pickup", "delivery"}:
        return lowered
    return None


def _clean_scalar(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    return value or None


def _normalise_item(item: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    quantity = None
    raw_quantity = item.get("quantity")
    if raw_quantity not in (None, ""):
        try:
            quantity = max(1, min(int(raw_quantity), 999))
        except Exception:
            quantity = None
    normalised: dict[str, Any] = {}
    if quantity is not None:
        # Omit an unspecified quantity so a later message cannot replace an
        # earlier explicit quantity with the parser's default.
        normalised["quantity"] = quantity

    product_id = _clean_scalar(item.get("product_id"))
    if product_id:
        normalised["product_id"] = product_id
        customizations = _clean_scalar(item.get("customizations"))
        if customizations:
            normalised["customizations"] = customizations
        return normalised

    custom_name = _clean_scalar(item.get("custom_name"))
    custom_unit = _clean_scalar(item.get("custom_unit"))
    custom_price = item.get("custom_price")
    if custom_name:
        normalised["custom_name"] = custom_name
    if custom_unit:
        normalised["custom_unit"] = custom_unit
    if custom_price is not None:
        try:
            normalised["custom_price"] = int(custom_price)
        except Exception:
            pass
    customizations = _clean_scalar(item.get("customizations"))
    if customizations:
        normalised["customizations"] = customizations
    if any(key in normalised for key in ("custom_name", "custom_unit", "custom_price")):
        return normalised
    return None


def _item_key(item: dict[str, Any]) -> str | None:
    product_id = _clean_scalar(item.get("product_id"))
    if product_id:
        return f"product:{product_id.lower()}"
    custom_name = _clean_scalar(item.get("custom_name"))
    if custom_name:
        return f"custom:{custom_name.lower()}"
    return None


def merge_items(existing: list[dict[str, Any]] | None, incoming: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    index: dict[str, int] = {}
    incoming_seen: set[str] = set()

    def add(item: dict[str, Any], *, source: str) -> None:
        normalised = _normalise_item(item)
        if not normalised:
            return
        key = _item_key(normalised)
        if not key:
            merged.append(normalised)
            return
        if key in index:
            current = merged[index[key]]
            # Duplicate lines inside one incoming message may be aggregated.
            # A later turn without an explicit quantity must not overwrite the
            # quantity already collected (e.g. "two cakes" then "the cake").
            duplicate_incoming = source == "incoming" and key in incoming_seen
            if duplicate_incoming and "quantity" in normalised and "quantity" in current:
                current["quantity"] = max(
                    1,
                    min(int(current.get("quantity", 1)) + int(normalised.get("quantity", 1)), 999),
                )
            else:
                current.update({k: v for k, v in normalised.items() if v is not None})
            if source == "incoming":
                incoming_seen.add(key)
            return
        index[key] = len(merged)
        merged.append(normalised)
        if source == "incoming":
            incoming_seen.add(key)

    for item in existing or []:
        add(item, source="existing")
    for item in incoming or []:
        add(item, source="incoming")
    return merged


def merge_intake(draft: dict[str, Any] | None, incoming: dict[str, Any] | None) -> dict[str, Any]:
    merged = {key: deepcopy(value) for key, value in (draft or {}).items() if key in DRAFT_FIELDS}
    incoming = incoming or {}

    for key in ("customer_name", "customer_phone", "delivery_address", "notes"):
        value = _clean_scalar(incoming.get(key))
        if value is not None:
            merged[key] = value

    delivery_type = _normalise_delivery_type(incoming.get("delivery_type"))
    if delivery_type is not None:
        merged["delivery_type"] = delivery_type

    delivery_date = incoming.get("delivery_date")
    if delivery_date is not None:
        if hasattr(delivery_date, "isoformat"):
            merged["delivery_date"] = delivery_date.isoformat()
        else:
            cleaned = _clean_scalar(delivery_date)
            if cleaned:
                merged["delivery_date"] = cleaned

    if "items" in incoming and isinstance(incoming.get("items"), list):
        merged_items = merge_items(merged.get("items") if isinstance(merged.get("items"), list) else [], incoming.get("items") or [])
        if merged_items:
            merged["items"] = merged_items

    # Never persist null/empty overwrites for existing values.
    for key in list(merged.keys()):
        if merged[key] is None:
            merged.pop(key, None)
        if key == "items" and not merged[key]:
            merged.pop(key, None)
    return merged


def compute_missing_fields(draft: dict[str, Any], db: Session | None = None) -> list[str]:
    missing: list[str] = []
    name = _clean_scalar(draft.get("customer_name"))
    if not name:
        missing.append("customer_name")

    phone = _clean_scalar(draft.get("customer_phone"))
    if not phone:
        missing.append("customer_phone")
    else:
        try:
            normalise_phone(phone)
        except Exception:
            missing.append("customer_phone")

    items = draft.get("items") if isinstance(draft.get("items"), list) else []
    if not items:
        missing.append("items")
    else:
        for item in items:
            if not isinstance(item, dict):
                missing.append("items")
                break
            if item.get("product_id"):
                continue
            if not _clean_scalar(item.get("custom_name")) or not _clean_scalar(item.get("custom_unit")) or item.get("custom_price") is None:
                missing.append("items")
                break
            try:
                if int(item.get("custom_price")) < 0:
                    missing.append("items")
                    break
            except Exception:
                missing.append("items")
                break

    delivery_type = _normalise_delivery_type(draft.get("delivery_type"))
    if delivery_type is None:
        missing.append("delivery_type")
    elif delivery_type == "delivery" and not _clean_scalar(draft.get("delivery_address")):
        missing.append("delivery_address")

    # Avoid asking for items if we already know they are missing; keep unique order.
    deduped: list[str] = []
    for field in missing:
        if field not in deduped:
            deduped.append(field)
    return deduped


def missing_field_question(missing_fields: list[str]) -> str:
    """Ask for the single next required detail, never a checklist of everything."""
    questions = {
        "customer_name": "Sure — what name should I put on the order?",
        "customer_phone": "What's the best phone number to reach you on?",
        "items": "What would you like to order from our menu?",
        "delivery_type": "Would you like pickup or delivery?",
        "delivery_address": "What's the delivery address?",
    }
    for field in missing_fields:
        if field in questions:
            return questions[field]
    return "Could you tell me a little more about what you'd like?"


def summarize_draft(draft: dict[str, Any], db: Session) -> str:
    name = _clean_scalar(draft.get("customer_name")) or "customer"
    phone = _clean_scalar(draft.get("customer_phone")) or "phone pending"
    parts: list[str] = []
    total = 0
    for item in draft.get("items") or []:
        if not isinstance(item, dict):
            continue
        try:
            quantity = max(1, min(int(item.get("quantity", 1)), 999))
        except (TypeError, ValueError):
            quantity = 1
        if item.get("product_id"):
            product = db.scalar(select(Product).where(Product.slug == item["product_id"]))
            if product:
                line_total = product.price_paise * quantity
                total += line_total
                parts.append(f"{quantity} × {product.name} (₹{line_total // 100})")
            else:
                parts.append(f"{quantity} × {item['product_id']} (unavailable)")
        elif item.get("custom_name"):
            custom_price = item.get("custom_price")
            if custom_price is not None:
                line_total = int(custom_price) * 100 * quantity
                total += line_total
                parts.append(f"{quantity} × {item['custom_name']} (₹{line_total // 100})")
            else:
                parts.append(f"{quantity} × {item['custom_name']} (price pending)")
    delivery = _normalise_delivery_type(draft.get("delivery_type")) or "pickup"
    summary = f"Proposal for {name} ({phone}): {', '.join(parts) or 'no items'}. "
    summary += f"Total ₹{total // 100}. {delivery.title()}."
    return summary


def get_conversation(db: Session, conversation_id: str) -> OrderConversation | None:
    return db.scalar(select(OrderConversation).where(OrderConversation.conversation_id == conversation_id))


def get_or_create_conversation(db: Session, conversation_id: str) -> OrderConversation:
    conversation = get_conversation(db, conversation_id)
    if conversation:
        return conversation
    conversation = OrderConversation(
        conversation_id=conversation_id,
        status="collecting",
        draft={},
        missing_fields=[],
        messages=[],
        proposal_revision=1,
        last_message_at=utcnow(),
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


def append_message(
    conversation: OrderConversation,
    role: str,
    content: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    messages = list(conversation.messages or [])
    entry: dict[str, Any] = {
        "role": role,
        "content": content,
        "createdAt": utcnow().isoformat(),
    }
    if metadata:
        entry.update(metadata)
    messages.append(entry)
    conversation.messages = messages[-MAX_MESSAGES:]
    conversation.last_message_at = utcnow()


def _item_product_id(item: Any) -> str | None:
    if isinstance(item, dict):
        return _clean_scalar(item.get("product_id"))
    value = getattr(item, "product_id", None)
    return _clean_scalar(value) if value is not None else None


def catalogue_item_errors(db: Session, items: list[Any] | None) -> list[str]:
    """Return catalogue product ids that do not exist or are not currently sellable."""
    errors: list[str] = []
    for item in items or []:
        product_id = _item_product_id(item)
        if not product_id:
            continue
        product = db.scalar(
            select(Product).where(
                Product.slug == product_id,
                Product.archived_at.is_(None),
                Product.is_available.is_(True),
            )
        )
        if not product:
            errors.append(product_id)
    return errors


def catalogue_price_snapshot(db: Session, items: list[Any] | None) -> dict[str, int]:
    """Freeze the catalogue prices the owner will see when reviewing a proposal."""
    snapshot: dict[str, int] = {}
    for item in items or []:
        product_id = _item_product_id(item)
        if not product_id or product_id in snapshot:
            continue
        product = db.scalar(
            select(Product).where(
                Product.slug == product_id,
                Product.archived_at.is_(None),
                Product.is_available.is_(True),
            )
        )
        if product:
            snapshot[product_id] = product.price_paise
    return snapshot


def price_snapshot_changes(
    db: Session,
    items: list[Any] | None,
    snapshot: dict[str, int] | None,
) -> list[str]:
    """Describe catalogue price or availability changes since the proposal was created."""
    if not snapshot:
        return []
    changes: list[str] = []
    seen: set[str] = set()
    for item in items or []:
        product_id = _item_product_id(item)
        if not product_id or product_id in seen:
            continue
        seen.add(product_id)
        if product_id not in snapshot:
            changes.append(f"{product_id} was not part of the reviewed price snapshot")
            continue
        product = db.scalar(
            select(Product).where(
                Product.slug == product_id,
                Product.archived_at.is_(None),
                Product.is_available.is_(True),
            )
        )
        if not product:
            changes.append(f"{product_id} is no longer available")
        elif product.price_paise != snapshot[product_id]:
            changes.append(
                f"{product.name}: ₹{snapshot[product_id] // 100} → ₹{product.price_paise // 100}"
            )
    return changes


def _proposal_payload(draft: dict[str, Any]) -> dict[str, Any]:
    payload = {key: deepcopy(draft[key]) for key in DRAFT_FIELDS if key in draft and draft[key] is not None}
    items: list[dict[str, Any]] = []
    for item in payload.get("items") or []:
        if not isinstance(item, dict):
            continue
        normalised = dict(item)
        if normalised.get("quantity") in (None, ""):
            normalised["quantity"] = 1
        items.append(normalised)
    if items:
        payload["items"] = items
    payload.setdefault("delivery_type", "pickup")
    payload.setdefault("notes", None)
    payload.setdefault("delivery_date", None)
    payload.setdefault("delivery_address", None)
    return payload


def _proposal_key(conversation: OrderConversation) -> str:
    digest = hashlib.sha256(conversation.conversation_id.encode("utf-8")).hexdigest()[:24]
    return f"order:{digest}:{conversation.proposal_revision}"


def finalize_conversation(
    db: Session,
    conversation: OrderConversation,
    *,
    actor_user_id: int | None,
    raw_intake_text: str | None,
) -> PendingAction | None:
    missing = compute_missing_fields(conversation.draft, db)
    conversation.missing_fields = missing
    if missing:
        conversation.status = "collecting"
        db.commit()
        db.refresh(conversation)
        return None

    invalid_products = catalogue_item_errors(db, conversation.draft.get("items") or [])
    if invalid_products:
        raise ValueError(
            "This proposal references a product that is not in the available catalogue: "
            + ", ".join(sorted(set(invalid_products)))
        )

    if conversation.status in {"approved", "rejected"}:
        return db.get(PendingAction, conversation.proposal_id) if conversation.proposal_id else None

    request = PublicOrderRequest.model_validate(_proposal_payload(conversation.draft))
    payload = request.model_dump(mode="json")
    payload["raw_intake_text"] = raw_intake_text
    payload["_price_snapshot"] = catalogue_price_snapshot(db, request.items)
    summary = summarize_draft(conversation.draft, db)
    key = _proposal_key(conversation)

    existing = db.get(PendingAction, conversation.proposal_id) if conversation.proposal_id else None
    if existing and existing.status == "pending":
        existing.payload = payload
        existing.summary = summary
        existing.missing_fields = []
        conversation.status = "proposed"
        db.commit()
        db.refresh(existing)
        db.refresh(conversation)
        return existing

    if existing and existing.status in {"approved", "rejected"}:
        conversation.status = existing.status
        db.commit()
        db.refresh(conversation)
        return existing

    by_key = db.scalar(select(PendingAction).where(PendingAction.idempotency_key == key))
    if by_key:
        if by_key.status == "pending":
            by_key.payload = payload
            by_key.summary = summary
            by_key.missing_fields = []
        conversation.proposal_id = by_key.id
        conversation.status = "proposed" if by_key.status == "pending" else by_key.status
        db.commit()
        db.refresh(by_key)
        db.refresh(conversation)
        return by_key

    action = PendingAction(
        agent_name="order_agent",
        action_type="create_order",
        payload=payload,
        summary=summary,
        status="pending",
        missing_fields=[],
        idempotency_key=key,
        resolved_by=None,
    )
    db.add(action)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        action = db.scalar(select(PendingAction).where(PendingAction.idempotency_key == key))
        if not action:
            raise
    else:
        db.refresh(action)

    conversation.proposal_id = action.id
    conversation.status = "proposed" if action.status == "pending" else action.status
    db.commit()
    db.refresh(conversation)
    return action


def mark_conversation_resolved(db: Session, proposal_id: int, status: str) -> None:
    conversation = db.scalar(select(OrderConversation).where(OrderConversation.proposal_id == proposal_id))
    if not conversation:
        return
    conversation.status = status
    if status == "approved":
        conversation.proposal_revision = max(1, int(conversation.proposal_revision or 1))
    conversation.last_message_at = utcnow()
    db.commit()


def sanitise_for_audit(text: str | None, limit: int = 240) -> str | None:
    if not text:
        return None
    redacted = re.sub(r"\b(?:\+?91[\s-]?)?[6-9]\d{9}\b", "[phone]", text)
    redacted = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[email]", redacted)
    redacted = re.sub(r"\s+", " ", redacted).strip()
    if len(redacted) > limit:
        return redacted[: limit - 3] + "..."
    return redacted


def conversation_response_data(conversation: OrderConversation) -> dict[str, Any]:
    return {
        "conversationStatus": conversation.status,
        "draft": deepcopy(conversation.draft or {}),
        "missingFields": list(conversation.missing_fields or []),
        "proposalId": conversation.proposal_id,
    }


def approved_order_number(db: Session, conversation: OrderConversation) -> str | None:
    if conversation.status != "approved" or not conversation.proposal_id:
        return None
    proposal = db.get(PendingAction, conversation.proposal_id)
    if not proposal or not isinstance(proposal.payload, dict):
        return None
    # The order number is not stored on proposal; find order by latest agent-created approved event is unreliable.
    # Instead, look up by matching raw intake/proposal id is not available. Use latest confirmed agent order? No.
    # Keep simple: return None; caller can include proposal id.
    return None

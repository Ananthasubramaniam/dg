from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, Callable
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Customer, OrderConversation, PendingAction, Product, utcnow
from app.schemas import PublicOrderRequest
from app.services.catalogue import list_available_products, product_to_out
from app.services.conversations import (
    compute_missing_fields,
    finalize_conversation,
    get_or_create_conversation,
    merge_intake,
    missing_field_question,
    summarize_draft,
)
from app.services.orders import create_order, list_orders, order_to_out


INDIA_TZ = ZoneInfo("Asia/Kolkata")


ORDER_STATUS_ALIASES: dict[str, str] = {
    "pending": "pending_confirmation",
    "pending confirmation": "pending_confirmation",
    "pending_confirmation": "pending_confirmation",
    "draft": "draft",
    "confirmed": "confirmed",
    "in production": "in_production",
    "in_production": "in_production",
    "preparing": "in_production",
    "in the kitchen": "in_production",
    "ready": "ready",
    "out for delivery": "out_for_delivery",
    "out_for_delivery": "out_for_delivery",
    "delivered": "delivered",
    "completed": "delivered",
    "complete": "delivered",
    "done": "delivered",
    "cancelled": "cancelled",
    "canceled": "cancelled",
}

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

_NAME_STOPWORDS = {
    "all",
    "any",
    "the",
    "my",
    "our",
    "me",
    "us",
    "recent",
    "latest",
    "open",
    "active",
    "pending",
    "completed",
    "complete",
    "done",
    "confirmed",
    "delivered",
    "cancelled",
    "canceled",
    "ready",
    "orders",
    "order",
    "this",
    "next",
    "week",
    "month",
    "year",
    "pickup",
    "delivery",
    "today",
    "tomorrow",
    "yesterday",
    *_WEEKDAYS,
}


def normalize_order_status(value: str | None) -> str | None:
    """Map conversational status words onto the stored order-status values."""
    if not value:
        return None
    key = re.sub(r"[\s_-]+", " ", value.strip().lower())
    return ORDER_STATUS_ALIASES.get(key)


def _parse_single_date(value: str) -> date | None:
    """Parse the date expressions owners use in chat into an India-local date."""
    text = value.strip().lower()
    today = datetime.now(INDIA_TZ).date()
    if "day after tomorrow" in text:
        return today + timedelta(days=2)
    if "tomorrow" in text:
        return today + timedelta(days=1)
    if "yesterday" in text:
        return today - timedelta(days=1)
    if "today" in text:
        return today
    for index, day in enumerate(_WEEKDAYS):
        if re.search(rf"\b{day}\b", text):
            delta = (index - today.weekday()) % 7
            return today + timedelta(days=delta or 7)
    iso_match = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
    if iso_match:
        try:
            return date(int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3)))
        except ValueError:
            return None
    date_match = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", text)
    if date_match:
        day, month = int(date_match.group(1)), int(date_match.group(2))
        year = int(date_match.group(3) or today.year)
        if year < 100:
            year += 2000
        try:
            return date(year, month, day)
        except ValueError:
            return None
    return None


def _india_day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=INDIA_TZ)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


_RETRIEVAL_VERBS = (
    "show",
    "list",
    "display",
    "find",
    "get",
    "see",
    "view",
    "give me",
    "tell me",
    "what are",
    "which are",
    "pull up",
    "look up",
    "search",
)


def is_order_retrieval(text: str) -> bool:
    """Return True when the message asks to look at existing orders."""
    lower = text.lower().strip()
    if not re.search(r"\border(?:s)?\b", lower):
        return False
    if re.search(r"\bhow to order\b", lower):
        return False
    if re.search(r"['’]s\s+orders?\b", lower):
        return True
    if re.match(r"^(?:all|recent|latest|any)\s+orders?\b", lower):
        return True
    if re.match(r"^orders?\b", lower):
        return True
    if re.match(r"^(?:which|what)\s+orders?\b", lower):
        return True
    prefix = (
        r"^(?:please\s+|pls\s+|can you\s+|could you\s+|would you\s+|will you\s+|"
        r"i want to\s+|i'd like to\s+|i would like to\s+)?"
    )
    verbs = "|".join(re.escape(verb) for verb in _RETRIEVAL_VERBS)
    return bool(re.match(rf"{prefix}(?:{verbs})\b", lower))


def _extract_query_customer(text: str) -> str | None:
    candidate: str | None = None
    possessive = re.search(r"([A-Za-z0-9][A-Za-z0-9'.\-]*)['’]s\s+orders?\b", text, re.IGNORECASE)
    if possessive:
        candidate = possessive.group(1)
    if candidate is None:
        for_pattern = re.search(
            r"\borders?\s+(?:for|of|by)\s+"
            r"([A-Za-z0-9][A-Za-z0-9 .'\-]{0,60}?)"
            r"(?=\s*(?:$|[?.!,]|\b(?:today|tomorrow|yesterday|this|next)\b))",
            text,
            re.IGNORECASE,
        )
        if for_pattern:
            candidate = for_pattern.group(1)
    if candidate is None:
        named = re.search(
            r"\bcustomer\s+(?:named\s+)?([A-Za-z0-9][A-Za-z0-9 .'\-]{0,60}?)(?=\s*(?:$|[?.!,]))",
            text,
            re.IGNORECASE,
        )
        if named:
            candidate = named.group(1)
    if candidate is None:
        return None
    name = candidate.strip(" .,")
    if not name or name.lower() in _NAME_STOPWORDS:
        return None
    words = name.lower().split()
    if all(word in _NAME_STOPWORDS for word in words):
        return None
    return name


def parse_order_query(text: str) -> dict[str, Any] | None:
    """Extract customer/date/status filters from a natural-language order query."""
    if not is_order_retrieval(text):
        return None
    lower = text.lower()
    query: dict[str, Any] = {}

    order_number = re.search(r"\bDG-\d{8}-\d{4}\b", text, re.IGNORECASE)
    if order_number:
        query["customer"] = order_number.group(0).upper()

    for alias in sorted(ORDER_STATUS_ALIASES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            query["status"] = ORDER_STATUS_ALIASES[alias]
            break

    day = _parse_single_date(text)
    if day:
        query["date"] = day.isoformat()

    if "customer" not in query:
        customer = _extract_query_customer(text)
        if customer:
            query["customer"] = customer
    return query


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]


class ToolRegistry:
    def __init__(self, tools: list[Tool]):
        self._tools = {tool.name: tool for tool in tools}

    def declarations(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "parameters_json_schema": tool.parameters,
            }
            for tool in self._tools.values()
        ]

    def execute(self, name: str, arguments: dict[str, Any]) -> Any:
        tool = self._tools.get(name)
        if not tool:
            raise ValueError(f"Unknown tool: {name}")
        return tool.handler(**(arguments or {}))


@dataclass
class OrderToolbox:
    db: Session
    actor_user_id: int | None = None
    conversation_id: str | None = None
    proposal_id: int | None = field(default=None, init=False)
    missing_fields: list[str] = field(default_factory=list, init=False)

    def build(self) -> ToolRegistry:
        return ToolRegistry(
            [
                Tool(
                    name="search_catalogue",
                    description="Search the live product catalogue. Use this before creating any order proposal.",
                    parameters={
                        "type": "OBJECT",
                        "properties": {
                            "query": {"type": "STRING", "description": "Product name or keyword"},
                            "category": {"type": "STRING", "description": "Optional category slug"},
                            "limit": {"type": "INTEGER", "minimum": 1, "maximum": 25},
                        },
                        "required": ["query"],
                    },
                    handler=self.search_catalogue,
                ),
                Tool(
                    name="get_product",
                    description="Get one product by its catalogue slug.",
                    parameters={
                        "type": "OBJECT",
                        "properties": {"slug": {"type": "STRING"}},
                        "required": ["slug"],
                    },
                    handler=self.get_product,
                ),
                Tool(
                    name="find_customer_by_phone",
                    description="Find an existing customer by phone number.",
                    parameters={
                        "type": "OBJECT",
                        "properties": {"phone": {"type": "STRING"}},
                        "required": ["phone"],
                    },
                    handler=self.find_customer_by_phone,
                ),
                Tool(
                    name="find_orders",
                    description=(
                        "Look up existing orders from the live database. Use this whenever the owner asks to show, "
                        "list, or find orders by customer, delivery date, or status. Never invent order records."
                    ),
                    parameters={
                        "type": "OBJECT",
                        "properties": {
                            "customer": {
                                "type": "STRING",
                                "description": "Customer name, phone number, or order number",
                            },
                            "status": {
                                "type": "STRING",
                                "description": (
                                    "Order status, such as pending, confirmed, in production, ready, "
                                    "out for delivery, delivered/completed, cancelled, or draft"
                                ),
                            },
                            "date": {
                                "type": "STRING",
                                "description": "Single delivery date, such as today, tomorrow, yesterday, or 2026-12-06",
                            },
                            "date_from": {"type": "STRING", "description": "Start of a delivery date range"},
                            "date_to": {"type": "STRING", "description": "End of a delivery date range"},
                            "limit": {"type": "INTEGER", "minimum": 1, "maximum": 100},
                        },
                    },
                    handler=self.find_orders,
                ),
                Tool(
                    name="get_business_rules",
                    description="Read the bakery's order rules. Never invent delivery fees or lead times.",
                    parameters={"type": "OBJECT", "properties": {}},
                    handler=self.get_business_rules,
                ),
                Tool(
                    name="create_order_proposal",
                    description=(
                        "Merge new order details into the current conversation draft and create or update a pending "
                        "order proposal when the draft is complete. Never creates a confirmed order. "
                        "Use live catalogue product ids/slugs, never invented prices. Pass only details present in the message."
                    ),
                    parameters={
                        "type": "OBJECT",
                        "properties": {
                            "customer_name": {"type": "STRING"},
                            "customer_phone": {"type": "STRING"},
                            "items": {
                                "type": "ARRAY",
                                "items": {
                                    "type": "OBJECT",
                                    "properties": {
                                        "product_id": {"type": "STRING"},
                                        "quantity": {"type": "INTEGER", "minimum": 1},
                                        "custom_name": {"type": "STRING"},
                                        "custom_unit": {"type": "STRING"},
                                        "custom_price": {"type": "INTEGER"},
                                        "customizations": {"type": "STRING"},
                                    },
                                },
                            },
                            "delivery_type": {"type": "STRING", "enum": ["pickup", "delivery"]},
                            "delivery_date": {"type": "STRING"},
                            "delivery_address": {"type": "STRING"},
                            "notes": {"type": "STRING"},
                            "raw_intake_text": {"type": "STRING"},
                        },
                    },
                    handler=self.create_order_proposal,
                ),
            ]
        )

    def search_catalogue(self, query: str, category: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
        products = list_available_products(self.db, category=category)
        needle = query.strip().lower()
        ranked = sorted(
            products,
            key=lambda p: SequenceMatcher(None, needle, f"{p.name} {p.description}".lower()).ratio(),
            reverse=True,
        )
        matches = [
            p
            for p in ranked
            if needle in p.name.lower()
            or needle in p.description.lower()
            or SequenceMatcher(None, needle, p.name.lower()).ratio() > 0.45
        ][: max(1, min(limit, 25))]
        return [product_to_out(p).model_dump(mode="json") for p in matches]

    def get_product(self, slug: str) -> dict[str, Any] | None:
        product = self.db.scalar(select(Product).where(Product.slug == slug, Product.archived_at.is_(None)))
        return product_to_out(product).model_dump(mode="json") if product else None

    def find_customer_by_phone(self, phone: str) -> dict[str, Any] | None:
        digits = "".join(ch for ch in phone if ch.isdigit())
        customer = self.db.scalar(select(Customer).where(Customer.phone.contains(digits[-10:])))
        if not customer:
            return None
        return {"id": customer.id, "name": customer.name, "phone": customer.phone}

    def find_orders(
        self,
        customer: str | None = None,
        status: str | None = None,
        date: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        normalized_status = normalize_order_status(status)
        if status and normalized_status is None:
            raise ValueError(f"Unknown order status: {status}")

        delivery_from: datetime | None = None
        delivery_to: datetime | None = None
        if date:
            day = _parse_single_date(date)
            if day is None:
                raise ValueError(f"Could not understand delivery date: {date}")
            delivery_from, end = _india_day_bounds(day)
            delivery_to = end - timedelta(microseconds=1)
        else:
            if date_from:
                start_day = _parse_single_date(date_from)
                if start_day is None:
                    raise ValueError(f"Could not understand start date: {date_from}")
                delivery_from = _india_day_bounds(start_day)[0]
            if date_to:
                end_day = _parse_single_date(date_to)
                if end_day is None:
                    raise ValueError(f"Could not understand end date: {date_to}")
                delivery_to = _india_day_bounds(end_day)[1] - timedelta(microseconds=1)

        orders = list_orders(
            self.db,
            status=normalized_status,
            q=customer.strip() if customer else None,
            delivery_from=delivery_from,
            delivery_to=delivery_to,
        )
        capped_limit = max(1, min(limit, 100))
        shown = orders[:capped_limit]
        return {
            "count": len(orders),
            "returned": len(shown),
            "filters": {
                "customer": customer,
                "status": normalized_status or status,
                "date": date,
                "dateFrom": date_from,
                "dateTo": date_to,
            },
            "orders": [order_to_out(order).model_dump(mode="json") for order in shown],
        }

    def get_business_rules(self) -> dict[str, Any]:
        return {
            "timezone": "Asia/Kolkata",
            "currency": "INR",
            "prices_are_inclusive_of_box": True,
            "delivery_fee": 0,
            "minimum_notice": "Please confirm delivery lead time with the owner before promising a date.",
            "custom_items": "Custom items need an explicit owner-entered price; agents must never invent one.",
            "website_orders": "Website orders are requests. The owner confirms them.",
        }

    def create_order_proposal(
        self,
        customer_name: str | None = None,
        customer_phone: str | None = None,
        items: list[dict[str, Any]] | None = None,
        delivery_type: str | None = None,
        delivery_date: str | None = None,
        delivery_address: str | None = None,
        notes: str | None = None,
        raw_intake_text: str | None = None,
    ) -> dict[str, Any]:
        if not self.conversation_id:
            raise ValueError("conversation_id is required for order proposals")
        conversation = get_or_create_conversation(self.db, self.conversation_id)
        if conversation.status == "approved":
            self.proposal_id = conversation.proposal_id
            return {
                "proposal_id": conversation.proposal_id,
                "status": "approved",
                "summary": "Conversation already approved. Start a new conversation for another order.",
                "missing_fields": [],
                "conversation_status": conversation.status,
            }

        incoming = {
            "customer_name": customer_name,
            "customer_phone": customer_phone,
            "items": items,
            "delivery_type": delivery_type,
            "delivery_date": delivery_date,
            "delivery_address": delivery_address,
            "notes": notes,
        }
        incoming = {k: v for k, v in incoming.items() if v is not None}
        conversation.draft = merge_intake(conversation.draft, incoming)
        action = finalize_conversation(
            self.db,
            conversation,
            actor_user_id=self.actor_user_id,
            raw_intake_text=raw_intake_text,
        )
        conversation = get_or_create_conversation(self.db, self.conversation_id)
        self.missing_fields = list(conversation.missing_fields or [])
        self.proposal_id = action.id if action else conversation.proposal_id
        return {
            "proposal_id": self.proposal_id,
            "status": action.status if action else conversation.status,
            "summary": action.summary if action else summarize_draft(conversation.draft, self.db),
            "missing_fields": self.missing_fields,
            "conversation_status": conversation.status,
            "draft": conversation.draft,
        }


def summarize_order_results(result: dict[str, Any]) -> str:
    """Turn a find_orders result into a short, readable owner-facing summary."""
    filters = result.get("filters") or {}
    count = int(result.get("count") or 0)
    orders = result.get("orders") or []

    descriptors: list[str] = []
    if filters.get("customer"):
        descriptors.append(f"for {filters['customer']}")
    if filters.get("status"):
        descriptors.append(f"with status {str(filters['status']).replace('_', ' ')}")
    if filters.get("date"):
        descriptors.append(f"for delivery on {filters['date']}")
    elif filters.get("dateFrom") or filters.get("dateTo"):
        descriptors.append(
            f"for deliveries from {filters.get('dateFrom') or 'the beginning'} "
            f"to {filters.get('dateTo') or 'now'}"
        )
    scope = (" " + " ".join(descriptors)) if descriptors else ""

    if count == 0:
        return f"I found no orders{scope}. Try a different customer, status, or date."

    noun = "order" if count == 1 else "orders"
    lines = [f"I found {count} {noun}{scope}:"]
    for order in orders:
        customer = order.get("customer") or {}
        status = str(order.get("status") or "").replace("_", " ")
        line = (
            f"- {order.get('orderNumber', 'unknown')} · "
            f"{customer.get('name', 'Unknown customer')} · "
            f"{status} · ₹{order.get('total', 0)}"
        )
        if order.get("deliveryDate"):
            line += f" · delivery {str(order['deliveryDate'])[:10]}"
        lines.append(line)
    returned = int(result.get("returned") or len(orders))
    if returned < count:
        lines.append(
            f"Showing the first {returned} of {count}; add a customer, status, or date to narrow it down."
        )
    return "\n".join(lines)


def _summary_for(request: PublicOrderRequest, db: Session) -> str:
    total = 0
    parts: list[str] = []
    for item in request.items:
        if item.product_id:
            product = db.scalar(select(Product).where(Product.slug == item.product_id))
            if product:
                line_total = product.price_paise * item.quantity
                total += line_total
                parts.append(f"{item.quantity} × {product.name} (₹{line_total // 100})")
                continue
        if item.custom_price is not None:
            line_total = item.custom_price * 100 * item.quantity
            total += line_total
            parts.append(f"{item.quantity} × {item.custom_name or 'Custom item'} (₹{line_total // 100})")
    delivery = "pickup" if request.delivery_type == "pickup" else "delivery"
    return (
        f"Proposal for {request.customer_name} ({request.customer_phone}): "
        f"{'; '.join(parts) or 'no items'}. Total ₹{total // 100}. {delivery.title()}."
    )


def create_pending_order_action(
    db: Session,
    request: PublicOrderRequest,
    *,
    agent_name: str,
    raw_intake_text: str | None = None,
    actor_user_id: int | None = None,
) -> PendingAction:
    payload = request.model_dump(mode="json")
    payload["raw_intake_text"] = raw_intake_text
    action = PendingAction(
        agent_name=agent_name,
        action_type="create_order",
        payload=payload,
        summary=_summary_for(request, db),
        status="pending",
        missing_fields=[],
        idempotency_key=f"agent-{uuid.uuid4().hex}",
        resolved_by=None,
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return action


_WORD_NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
}


def _product_aliases(product: Product) -> list[str]:
    name = product.name.strip().lower()
    aliases = [name]
    if name.startswith("traditional "):
        aliases.append(name[len("traditional ") :])
    return aliases


def _quantity_value(token: str) -> int:
    token = token.lower()
    return _WORD_NUMBERS.get(token, int(token) if token.isdigit() else 1)


def _extract_quantity(text: str, product: Product) -> int | None:
    number = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)"
    for term in _product_aliases(product):
        pattern = rf"\b({number})\b(?:\s+\w+){{0,5}}\s+{re.escape(term)}\b"
        match = re.search(pattern, text)
        if match:
            return max(1, min(_quantity_value(match.group(1)), 999))
    match = re.search(r"(?:x|×|qty\s*[:=]?)\s*(\d+)", text)
    if match:
        return max(1, min(int(match.group(1)), 999))
    return None


def parse_order_message(db: Session, text: str) -> dict[str, Any]:
    """Deterministic fallback parser used when no LLM key is configured or the LLM fails."""
    products = list_available_products(db)
    lower = text.lower()

    phone_match = None
    for match in re.finditer(r"(?<!\d)(?:\+?91[\s-]?)?(\d{10})(?!\d)", text):
        phone_match = match.group(1)
        break

    name = None
    name_patterns = [
        r"(?:my name is|i am|i'm|name\s*(?:is|[:=-]))\s*"
        r"([A-Za-z][A-Za-z .'\-]{0,50}?)"
        r"(?=\s*(?:phone|mobile|contact|whatsapp|[,.!?]|$|\n))",
        r"^([A-Za-z][A-Za-z .'\-]{0,50}?)\s*(?:here|this side)",
        # Leading name followed by an order-intent phrase, e.g. "Aisha wants..."
        # Anchored near start to avoid matching product names mid-message.
        r"^(?:\s*(?:so|hi|hey|hello|and|also)[,!\s]+)?"
        r"([A-Za-z][A-Za-z'.-]*(?:\s+[A-Za-z][A-Za-z'.-]*){0,2})\s+"
        r"(?:would\s+like|is\s+looking\s+for|has\s+ordered|is\s+ordering|wants|want|needs|need|ordered)\b",
    ]
    disallowed_name_words = {
        "i", "we", "he", "she", "they", "it", "you", "someone", "anyone",
        "customer", "client", "person", "order", "please",
    }
    for pattern in name_patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
        if match:
            candidate = match.group(1).strip(" .,\n")
            if candidate.lower() in disallowed_name_words:
                continue
            name = candidate
            break

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    matched_items: list[dict[str, Any]] = []
    used_names: set[str] = set()
    for line in lines:
        line_lower = line.lower()
        best: tuple[float, Product] | None = None
        for product in products:
            score = SequenceMatcher(None, line_lower, product.name.lower()).ratio()
            if product.name.lower() in line_lower:
                score = max(score, 0.95)
            for alias in _product_aliases(product):
                if alias != product.name.lower() and alias in line_lower:
                    score = max(score, 0.94)
            if score > (best[0] if best else 0.62):
                best = (score, product)
        if not best or best[1].slug in used_names:
            continue
        product = best[1]
        used_names.add(product.slug)
        item: dict[str, Any] = {"product_id": product.slug}
        quantity = _extract_quantity(line_lower, product)
        if quantity is not None:
            item["quantity"] = quantity
        matched_items.append(item)

    needs_clarification: str | None = None
    if not matched_items and "cake" in lower:
        # A custom cake request should be routed to the owner, not priced by the agent.
        needs_clarification = (
            "This sounds like a custom cake. Please add the flavour/size and the owner-approved unit price."
        )

    delivery_type = None
    if "delivery" in lower or "deliver" in lower:
        delivery_type = "delivery"
    elif "pickup" in lower or "pick up" in lower or "pick-up" in lower:
        delivery_type = "pickup"
    delivery_date = _parse_delivery_date(lower)
    address = None
    address_match = re.search(r"address\s*[:\-]\s*(.+)", text, flags=re.IGNORECASE)
    if address_match:
        address = address_match.group(1).strip()

    missing: list[str] = []
    if not name:
        missing.append("customer_name")
    if not phone_match:
        missing.append("customer_phone")
    if not matched_items:
        missing.append("items")
    if delivery_type is None:
        missing.append("delivery_type")
    if delivery_type == "delivery" and not address:
        missing.append("delivery_address")

    result = {
        "customer_name": name,
        "customer_phone": phone_match,
        "items": matched_items,
        "delivery_type": delivery_type,
        "delivery_date": delivery_date,
        "delivery_address": address,
        "raw_intake_text": text,
        "missing_fields": missing,
    }
    if needs_clarification:
        result["needs_clarification"] = [needs_clarification]
    return result


def _parse_delivery_date(text: str) -> str | None:
    now = datetime.now(INDIA_TZ)
    target = None
    if "tomorrow" in text:
        target = now + timedelta(days=1)
    elif "today" in text:
        target = now
    else:
        weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        for index, day in enumerate(weekdays):
            if day in text:
                delta = (index - now.weekday()) % 7
                target = now + timedelta(days=delta or 7)
                break
        if not target:
            date_match = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", text)
            if date_match:
                day, month = int(date_match.group(1)), int(date_match.group(2))
                year = int(date_match.group(3) or now.year)
                if year < 100:
                    year += 2000
                try:
                    target = now.replace(year=year, month=month, day=day)
                except ValueError:
                    target = None
    if target is None:
        return None
    target = target.replace(hour=11, minute=0, second=0, microsecond=0)
    if target < now:
        target += timedelta(days=1)
    return target.isoformat()


def approve_pending_order(db: Session, action: PendingAction, actor_user_id: int):
    if action.status != "pending":
        raise ValueError("Proposal is not pending")
    payload = dict(action.payload or {})
    raw_text = payload.pop("raw_intake_text", None)
    request = PublicOrderRequest.model_validate(payload)
    order = create_order(
        db,
        request,
        source="agent",
        status="confirmed",
        actor_type="owner",
        actor_user_id=actor_user_id,
    )
    order.raw_intake_text = raw_text
    action.status = "approved"
    action.resolved_by = actor_user_id
    action.resolved_at = utcnow()
    db.commit()
    return order

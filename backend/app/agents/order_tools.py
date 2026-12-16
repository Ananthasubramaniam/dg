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

from app.agents.intent import (
    BARE_NUMBER_RE,
    ORDER_NOUN_RE,
    PHONE_RE,
    looks_like_person_name,
)
from app.models import Customer, OrderConversation, PendingAction, Product, utcnow
from app.schemas import PublicOrderRequest
from app.services.catalogue import list_available_products, product_to_out
from app.services.conversations import (
    catalogue_item_errors,
    compute_missing_fields,
    finalize_conversation,
    get_or_create_conversation,
    merge_intake,
    missing_field_question,
    price_snapshot_changes,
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

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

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

    iso_match = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
    if iso_match:
        try:
            return date(int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3)))
        except ValueError:
            return None

    # "5 December", "5th of Dec", "5 Dec 2026".
    month_day = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]{3,9})(?:\s+(\d{4}))?\b",
        text,
    )
    if month_day and month_day.group(2) in _MONTHS:
        parsed = _month_name_date(
            int(month_day.group(1)), _MONTHS[month_day.group(2)], month_day.group(3), today
        )
        if parsed:
            return parsed

    # "December 5", "Dec 5th 2026".
    day_month = re.search(
        r"\b([a-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s+(\d{4}))?\b",
        text,
    )
    if day_month and day_month.group(1) in _MONTHS:
        parsed = _month_name_date(
            int(day_month.group(2)), _MONTHS[day_month.group(1)], day_month.group(3), today
        )
        if parsed:
            return parsed

    date_match = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", text)
    if date_match:
        first, second = int(date_match.group(1)), int(date_match.group(2))
        year_text = date_match.group(3)
        if first > 12 >= second:
            day, month = first, second
        elif second > 12 >= first:
            # Month-first input such as 12/25.
            day, month = second, first
        else:
            day, month = first, second
        if year_text:
            year = int(year_text)
            if year < 100:
                year += 2000
            try:
                return date(year, month, day)
            except ValueError:
                return None
        try:
            candidate = date(today.year, month, day)
        except ValueError:
            return None
        # A yearless date that has already passed (e.g. 01/01 in December)
        # almost always refers to the coming year.
        if candidate < today:
            try:
                candidate = date(today.year + 1, month, day)
            except ValueError:
                return None
        return candidate

    for index, day in enumerate(_WEEKDAYS):
        if re.search(rf"\b{day}\b", text):
            delta = (index - today.weekday()) % 7
            return today + timedelta(days=delta or 7)
    return None


def _month_name_date(day: int, month: int, year_text: str | None, today: date) -> date | None:
    if year_text:
        try:
            return date(int(year_text), month, day)
        except ValueError:
            return None
    try:
        candidate = date(today.year, month, day)
    except ValueError:
        return None
    if candidate < today:
        try:
            candidate = date(today.year + 1, month, day)
        except ValueError:
            return None
    return candidate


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
        invalid_products = catalogue_item_errors(self.db, items or [])
        if invalid_products:
            message = (
                "I can only create proposals for products in the live catalogue. "
                "Unknown or unavailable: " + ", ".join(sorted(set(invalid_products)))
            )
            return {
                "proposal_id": None,
                "status": "error",
                "summary": message,
                "error": message,
                "missing_fields": list(self.missing_fields or []),
                "draft": None,
            }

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
            "delivery_date": _normalise_delivery_date(delivery_date),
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


_NAME_STRONG_STOP_TOKENS = {
    "phone",
    "mobile",
    "contact",
    "whatsapp",
    "number",
    "no",
    "please",
    "for",
    "and",
    "the",
    "a",
    "an",
    "i",
    "we",
    "he",
    "she",
    "they",
    "it",
    "you",
    "is",
    "are",
    "am",
    "was",
    "were",
    "has",
    "have",
    "had",
    "would",
    "will",
    "can",
    "could",
    "should",
    "want",
    "wants",
    "need",
    "needs",
    "like",
    "would",
    "ordered",
    "ordering",
    "looking",
    "interested",
    "order",
    "orders",
    "qty",
    "quantity",
}
_NAME_WEAK_STOP_TOKENS = {
    "delivery",
    "pickup",
    "deliver",
    "today",
    "tomorrow",
    "yesterday",
    "here",
    "this",
    "side",
    "address",
    "cake",
    "cakes",
    "cookie",
    "cookies",
    "chocolate",
    "chocolates",
    "brownie",
    "brownies",
    "muffin",
    "muffins",
    "bread",
    "breads",
    *_WORD_NUMBERS,
}
_NAME_INTRO_RE = re.compile(
    r"\b(?:my\s+name\s+is|i\s+am|i'm|name\s*(?:is|[:=-]))\s*([^\n]+)",
    re.IGNORECASE | re.UNICODE,
)
_NAME_LEAD_RE = re.compile(
    r"^(?:\s*(?:so|hi|hey|hello|and|also)[,!\s]+)?"
    r"((?:[^\W\d_]|[0-9])[\w.'’\-]*(?:\s+(?:[^\W\d_]|[0-9])[\w.'’\-]*){0,2})\s+"
    r"(?:would\s+like|is\s+looking\s+for|has\s+ordered|is\s+ordering|wants|want|needs|need|ordered)\b",
    re.IGNORECASE | re.UNICODE,
)


def _clean_name_candidate(raw: str) -> str | None:
    # Never let a phone number become part of the name.
    raw = re.split(r"(?<!\d)(?:\+?91[\s-]?)?\d{10}(?!\d)", raw)[0]
    parts: list[str] = []
    for token in raw.strip().split():
        core = token.strip(" ,;:!?\"'()[]")
        key = core.strip(".").lower()
        is_initial = token.rstrip().endswith(".") and len(key) <= 2
        if not key or (key in _NAME_STRONG_STOP_TOKENS and not is_initial):
            break
        # Words such as "delivery" can start a genuine name ("Delivery User")
        # but still mark the end of a name once one part has been read.
        if parts and not is_initial and key in _NAME_WEAK_STOP_TOKENS:
            break
        if not re.search(r"[^\W\d_]", core, re.UNICODE):
            break
        parts.append(core)
        # A comma/semicolon/colon or sentence punctuation ends the name clause.
        if token.rstrip().endswith((",", ";", ":", "!", "?")):
            break
        # A trailing period ends the sentence unless the token is an initial.
        if token.rstrip().endswith(".") and len(key) > 2:
            break
        if len(parts) >= 5:
            break
    if not parts:
        return None
    name = " ".join(parts).strip(" .,!?\n")
    if not name or ORDER_NOUN_RE.search(name):
        return None
    return name


def _extract_person_name(text: str) -> str | None:
    intro = _NAME_INTRO_RE.search(text)
    if intro:
        candidate = _clean_name_candidate(intro.group(1))
        if candidate:
            return candidate
    lead = _NAME_LEAD_RE.search(text)
    if lead:
        candidate = _clean_name_candidate(lead.group(1))
        if candidate:
            return candidate
    here = re.match(
        r"^\s*((?:[^\W\d_]|[0-9])[\w.'’\-]*(?:\s+(?:[^\W\d_]|[0-9])[\w.'’\-]*){0,3})\s+"
        r"(?:here|this\s+side)\b",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    if here:
        return _clean_name_candidate(here.group(1))
    return None


def _alias_regex(alias: str) -> str:
    return re.escape(alias) + r"(?:s|es)?"


def _product_aliases(product: Product) -> list[str]:
    name = product.name.strip().lower()
    aliases = [name]
    if name.startswith("traditional "):
        aliases.append(name[len("traditional ") :])
    return aliases


def _quantity_value(token: str) -> int:
    token = token.lower()
    return _WORD_NUMBERS.get(token, int(token) if token.isdigit() else 1)


_NUMBER_TOKEN = (
    r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)"
)


def _extract_quantity(text: str, product: Product) -> int | None:
    """Extract a piece count for one product, ignoring weights such as 1.5 kg."""
    for term in sorted(_product_aliases(product), key=len, reverse=True):
        alias = _alias_regex(term)
        dozen = re.search(
            rf"\b({_NUMBER_TOKEN}|a|an)\s+(?:dozen|dz)\b(?:\s+\w+){{0,4}}\s+{alias}\b",
            text,
        )
        if dozen:
            token = dozen.group(1).lower()
            count = 1 if token in {"a", "an"} else _quantity_value(token)
            return max(1, min(count * 12, 999))
        # "2 x product" is a piece count; "2 x 1.5 kg product" still counts 2.
        before = re.search(
            rf"\b({_NUMBER_TOKEN})\s*(?:x|×)\b(?:\s+\w+){{0,5}}\s+{alias}\b",
            text,
        )
        if before:
            return max(1, min(_quantity_value(before.group(1)), 999))
        after = re.search(
            rf"{alias}\b(?:\s+\w+){{0,3}}\s*(?:x|×)\s*({_NUMBER_TOKEN})\b",
            text,
        )
        if after:
            return max(1, min(_quantity_value(after.group(1)), 999))
        # Bare count next to the product, but never a weight/measurement.
        pattern = (
            rf"(?<![\d.])({_NUMBER_TOKEN})(?![\d.])"
            rf"(?!\s*(?:kg|kgs|g|gm|gms|grams?)\b)"
            rf"(?:\s+\w+){{0,5}}\s+{alias}\b"
        )
        match = re.search(pattern, text)
        if match:
            return max(1, min(_quantity_value(match.group(1)), 999))
    match = re.search(r"\bqty\s*[:=]?\s*(\d+)(?![\d.])", text)
    if match:
        return max(1, min(int(match.group(1)), 999))
    match = re.search(r"\b(?:x|×)\s*(\d+)(?![\d.])", text)
    if match:
        return max(1, min(int(match.group(1)), 999))
    return None


def _product_mentions(products: list[Product], line_lower: str) -> list[tuple[int, int, Product]]:
    """Locate every distinct catalogue product mentioned in one line, in order."""
    mentions: list[tuple[int, int, Product]] = []
    for product in products:
        best: tuple[int, int] | None = None
        for alias in _product_aliases(product):
            for match in re.finditer(rf"\b{_alias_regex(alias)}\b", line_lower):
                if best is None or match.start() < best[0]:
                    best = (match.start(), match.end())
        if best is not None:
            mentions.append((best[0], best[1], product))
    mentions.sort(key=lambda entry: (entry[0], -(entry[1] - entry[0])))
    distinct: list[tuple[int, int, Product]] = []
    covered_until = -1
    for start, end, product in mentions:
        if start < covered_until:
            continue
        distinct.append((start, end, product))
        covered_until = end
    return distinct


def _match_products_in_line(products: list[Product], line_lower: str) -> list[Product]:
    """Return every catalogue product explicitly named in a line, not just the best one."""
    mentions = _product_mentions(products, line_lower)
    if mentions:
        return [product for _start, _end, product in mentions]
    best: tuple[float, Product] | None = None
    for product in products:
        score = SequenceMatcher(None, line_lower, product.name.lower()).ratio()
        if score > (best[0] if best else 0.62):
            best = (score, product)
    return [best[1]] if best else []


def parse_order_message(db: Session, text: str) -> dict[str, Any]:
    """Deterministic fallback parser used when no LLM key is configured or the LLM fails."""
    products = list_available_products(db)
    lower = text.lower()

    phone_match = None
    for match in re.finditer(r"(?<!\d)(?:\+?91[\s-]?)?(\d{10})(?!\d)", text):
        phone_match = match.group(1)
        break

    name = _extract_person_name(text)
    disallowed_name_words = {
        "i", "we", "he", "she", "they", "it", "you", "someone", "anyone",
        "customer", "client", "person", "order", "please",
    }
    if name and name.lower() in disallowed_name_words:
        name = None

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    matched_items: list[dict[str, Any]] = []
    for line in lines:
        line_lower = line.lower()
        mentions = _product_mentions(products, line_lower)
        if mentions:
            previous_end = 0
            for _start, end, product in mentions:
                # Quantities usually precede the product ("2 x cake"), so the
                # slice after the previous product belongs to this product.
                segment = line_lower[previous_end:end]
                item: dict[str, Any] = {"product_id": product.slug}
                quantity = _extract_quantity(segment, product)
                if quantity is not None:
                    item["quantity"] = quantity
                size = _size_from_text(segment)
                if size:
                    item["customizations"] = size
                matched_items.append(item)
                previous_end = end
            continue

        # Fuzzy fallback for a product name that is slightly misspelled.
        guesses = _match_products_in_line(products, line_lower)
        if not guesses:
            continue
        product = guesses[0]
        item = {"product_id": product.slug}
        quantity = _extract_quantity(line_lower, product)
        if quantity is not None:
            item["quantity"] = quantity
        size = _size_from_text(line_lower)
        if size:
            item["customizations"] = size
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


_SIZE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(kg|kgs|g|gm|gms|grams?)\b", re.IGNORECASE)
_PIECE_RE = re.compile(r"\b(\d+)\s*(pcs?|pieces?|dozen|boxes?|box)\b", re.IGNORECASE)
_QUANTITY_CHANGE_RE = re.compile(
    r"\b(?:change|make|update|set|switch|correct|edit|replace)\b[^.\n]*?\b(?:to|into)\s+(\d+)\b",
    re.IGNORECASE,
)
_NAME_CHANGE_RE = re.compile(
    r"\b(?:change|set|update|correct|edit)\b[^.\n]*\bname\b[^.\n]*\b(?:to|into)\b\s*(.+)$",
    re.IGNORECASE,
)
_PHONE_CHANGE_RE = re.compile(
    r"\b(?:change|set|update|correct|edit)\b[^.\n]*\b(?:phone|mobile|number)\b[^.\n]*\b(?:to|into)\b\s*([+\d][\d\s-]{4,})",
    re.IGNORECASE,
)
_ADDRESS_CHANGE_RE = re.compile(
    r"\b(?:change|set|update|correct|edit)\b[^.\n]*\baddress\b[^.\n]*\b(?:to|into)\b\s*(.+)$",
    re.IGNORECASE,
)


def _with_quantity(item: dict[str, Any], quantity: int) -> dict[str, Any]:
    updated = dict(item)
    updated["quantity"] = max(1, min(quantity, 999))
    return updated


def _with_size(item: dict[str, Any], size: str) -> dict[str, Any]:
    updated = dict(item)
    if updated.get("custom_name") and not updated.get("custom_unit"):
        updated["custom_unit"] = size
        return updated
    existing = (updated.get("customizations") or "").strip()
    if size.lower() not in existing.lower():
        updated["customizations"] = f"{existing}; {size}" if existing else size
    return updated


def _size_from_text(text: str) -> str | None:
    match = _SIZE_RE.search(text)
    if not match:
        return None
    unit = match.group(2).lower()
    if unit.startswith("kg"):
        unit = "kg"
    elif unit.startswith("gm") or unit == "g":
        unit = "g"
    else:
        unit = "g"
    return f"{match.group(1)} {unit}"


def _quantity_from_text(text: str) -> int | None:
    match = _QUANTITY_CHANGE_RE.search(text)
    if match:
        return int(match.group(1))
    match = _PIECE_RE.search(text)
    if match:
        return int(match.group(1))
    match = BARE_NUMBER_RE.match(text.strip())
    if match:
        return int(match.group(1))
    return None


def _remove_matching_items(db: Session, items: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    lower = text.lower()
    products = {product.slug: product for product in list_available_products(db)}
    remaining: list[dict[str, Any]] = []
    removed = False
    for item in items:
        label_parts: list[str] = []
        product_id = item.get("product_id")
        if product_id:
            label_parts.extend(part for part in str(product_id).split("-") if len(part) > 2)
            product = products.get(product_id)
            if product:
                label_parts.extend(product.name.lower().split())
        if item.get("custom_name"):
            label_parts.extend(str(item["custom_name"]).lower().split())
        if any(part.strip(".,") and part.strip(".,") in lower for part in label_parts):
            removed = True
            continue
        remaining.append(item)
    if not removed and len(items) == 1 and re.search(r"\b(?:it|that|this)\b", lower):
        return []
    return remaining


def interpret_order_message(
    db: Session,
    text: str,
    *,
    draft: dict[str, Any] | None = None,
    missing_fields: list[str] | None = None,
    last_assistant: str | None = None,
    intent: str = "order_request",
) -> dict[str, Any]:
    """Interpret an order message using the current draft and recent context.

    The plain parser can only read one message.  This wrapper fills the gaps for
    short contextual replies ("Asha", "tomorrow", "1 kg", "change it to 2 kg")
    without inventing values that were not supplied.
    """
    result = parse_order_message(db, text)
    draft = draft or {}
    missing = list(missing_fields if missing_fields is not None else compute_missing_fields(draft, db))
    draft_items = [item for item in (draft.get("items") or []) if isinstance(item, dict)]
    lower = text.strip().lower()
    stripped = text.strip(" .,!?\n")

    # A bare reply to "what name should I put on the order?"
    if (
        not result.get("customer_name")
        and "customer_name" in missing
        and looks_like_person_name(text, lower)
    ):
        result["customer_name"] = stripped

    if intent == "correction":
        name_match = _NAME_CHANGE_RE.search(text)
        if name_match:
            result["customer_name"] = name_match.group(1).strip(" .,!?\n")

        phone_match = _PHONE_CHANGE_RE.search(text)
        if phone_match:
            phone = PHONE_RE.search(phone_match.group(1))
            if phone:
                result["customer_phone"] = phone.group(1)

        address_match = _ADDRESS_CHANGE_RE.search(text)
        if address_match:
            result["delivery_address"] = address_match.group(1).strip(" .,!?\n")

        if re.search(r"\b(?:remove|delete|drop)\b", lower):
            result.pop("items", None)
            result["items_override"] = _remove_matching_items(db, draft_items, lower)
            return result

        if result.get("items"):
            # Replace the current line when the customer says "change/switch/
            # replace X to Y"; otherwise treat it as an additional item.
            if re.search(r"\b(?:change|switch|replace|instead|correct|not|but)\b", lower):
                old_item = draft_items[0] if len(draft_items) == 1 else None
                replacement: list[dict[str, Any]] = []
                for item in result["items"]:
                    updated = dict(item)
                    if old_item and "quantity" not in updated and old_item.get("quantity"):
                        updated["quantity"] = old_item["quantity"]
                    replacement.append(updated)
                result.pop("items", None)
                result["items_override"] = replacement

        if not result.get("items") and not result.get("items_override") and len(draft_items) == 1:
            quantity = _quantity_from_text(text)
            size = _size_from_text(text)
            if quantity is not None or size is not None:
                updated = draft_items[0]
                if quantity is not None:
                    updated = _with_quantity(updated, quantity)
                if size is not None:
                    updated = _with_size(updated, size)
                result["items"] = [updated]

    elif intent in {"order_answer", "order_request"} and len(draft_items) == 1:
        if not result.get("items"):
            quantity = _quantity_from_text(text)
            size = _size_from_text(text)
            # Only a bare number or a piece/weight reply should update the
            # existing line; a fresh product name is handled by the parser.
            if quantity is not None or size is not None:
                updated = draft_items[0]
                if quantity is not None:
                    updated = _with_quantity(updated, quantity)
                if size is not None:
                    updated = _with_size(updated, size)
                result["items"] = [updated]

    # Keep the parser's own custom-item clarification if it already fired.
    if not result.get("needs_clarification") and ORDER_NOUN_RE.search(text) and not draft_items and not result.get("items"):
        if re.search(r"\bcustom\s+cake\b", lower):
            result["needs_clarification"] = [
                "This sounds like a custom cake. Please add the flavour/size and the owner-approved unit price."
            ]

    return result


def _normalise_delivery_date(value: str | None) -> str | None:
    """Turn relative dates such as 'tomorrow' into the ISO format the schema expects."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    parsed = _parse_delivery_date(text.lower())
    return parsed or text


def _parse_delivery_date(text: str) -> str | None:
    day = _parse_single_date(text)
    if day is None:
        return None
    target = datetime.combine(day, time(11, 0), tzinfo=INDIA_TZ)
    return target.isoformat()


def approve_pending_order(db: Session, action: PendingAction, actor_user_id: int):
    if action.status != "pending":
        raise ValueError("Proposal is not pending")
    payload = dict(action.payload or {})
    raw_text = payload.pop("raw_intake_text", None)
    price_snapshot = payload.pop("_price_snapshot", None)
    request = PublicOrderRequest.model_validate(payload)
    changes = price_snapshot_changes(db, request.items, price_snapshot)
    if changes:
        raise ValueError(
            "Catalogue prices or availability changed after this proposal was reviewed: "
            + "; ".join(changes)
            + ". Please edit the proposal and review the new total before approving."
        )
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

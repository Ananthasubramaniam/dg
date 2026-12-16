"""Lightweight conversational intent detection for the order agent.

The order agent is used both for real order intake and for general bakery
chat.  Classifying the message before running the intake workflow stops
greetings, catalogue questions, and ambiguous replies from being turned into
a missing-information checklist.
"""

from __future__ import annotations

import re
from typing import Literal

Intent = Literal[
    "greeting",
    "thanks",
    "catalogue",
    "order_request",
    "order_answer",
    "correction",
    "order_status",
    "cancellation",
    "ambiguous",
    "general",
    "unrelated",
]


GREETING_RE = re.compile(
    r"^(?:hi+|hello+|hey+|heya|yo|namaste|greetings|good\s+(?:morning|afternoon|evening))"
    r"(?:\s+(?:there|team|all|everyone))?[\s,.!?]*$",
    re.IGNORECASE,
)

THANKS_RE = re.compile(r"^(?:thanks|thank\s+you|thx|ty|cheers)[\s,.!?]*$", re.IGNORECASE)

CANCEL_RE = re.compile(
    r"\b(?:cancel|discard|forget|scrap|drop|stop)\b[^.?!]*"
    r"\b(?:order|proposal|draft|this|that|it)\b"
    r"|\b(?:i\s+(?:want|would\s+like)\s+to\s+cancel|cancel\s+(?:my|the|this)\s+order)\b",
    re.IGNORECASE,
)

ORDER_STATUS_RE = re.compile(
    r"(?:\b(?:what(?:'s|s| is)|where(?:'s|s| is)|status\s+of|status\s+for|track|check|is)\b"
    r"[^.?!]*\b(?:my|the|this)\s+order\b)"
    r"|(?:\bmy\s+order\b[^.?!]*\b(?:status|ready|confirmed|delivered|prepared|cancelled|when)\b)"
    r"|(?:\b(?:about|on)\s+(?:my|the|this)\s+order\b)"
    r"|(?:^\s*order\s+status\b)",
    re.IGNORECASE,
)

CORRECTION_RE = re.compile(
    r"\b(?:change|update|make|set|switch|correct|edit|replace|amend)\b[^.?!]*\b(?:to|into)\b"
    r"|\binstead\b"
    r"|\bactually\b"
    r"|\b(?:remove|delete|drop)\b"
    r"|(?:\balso\s+add\b|\badd\b[^.?!]*\balso\b)"
    r"|(?:\bnot\b[^.?!]*\bbut\b)",
    re.IGNORECASE,
)

CATALOGUE_RE = re.compile(
    r"\b(?:menu|catalogue|catalog)\b"
    r"|\bflavou?rs?\b"
    r"|\bwhat\s+do\s+you\s+(?:have|sell|offer|make)\b"
    r"|\bwhat(?:'s|s| is| are)\s+(?:available|on\s+the\s+menu)\b"
    r"|\b(?:available|availability)\b"
    r"|\b(?:price|prices|cost|how\s+much|rate|rates)\b"
    r"|\bdo\s+you\s+(?:have|sell|make|offer)\b"
    r"|\b(?:options|range|varieties|variety)\b"
    r"|\b(?:eggless|vegan|gluten[\s-]?free|ingredients?)\b"
    r"|\b(?:best\s?seller|signature|recommend|recommendation)\b"
    r"|\btell\s+me\s+about\b"
    r"|\bwhat\s+about\b"
    r"|\b(?:info|information|details?)\s+(?:on|about)\b"
    r"|\b(?:what|which)\b[^.?!]*\b(?:cakes?|chocolates?|cookies?|muffins?|cupcakes?|"
    r"breads?|pizza|desserts?|treats?)\b",
    re.IGNORECASE,
)

ORDER_NOUN_RE = re.compile(
    r"\b(?:cakes?|chocolates?|cookies?|brownies?|muffins?|cupcakes?|breads?|pizzas?|"
    r"tarts?|pastr(?:y|ies)|desserts?|cheesecakes?|black\s+forest|ganache|mousse|"
    r"truffles?|croissants?|doughnuts?|donuts?|macarons?|biscuits?|buns?|focaccia|"
    r"pita|tea\s+cakes?|milk\s+buns?|burger\s+buns?|fudge)\b",
    re.IGNORECASE,
)

ORDER_VERB_RE = re.compile(
    r"\bi\s+(?:want|need|would\s+like|'d\s+like)\b"
    r"|\b(?:can|could)\s+i\s+(?:get|order|have)\b"
    r"|\b(?:please\s+)?(?:order|buy|get)\s+(?:me|us)\b"
    r"|\b(?:place|start|make|create)\s+(?:an?\s+|my\s+)?order\b"
    r"|\bi(?:'ll|\s+will)\s+take\b"
    r"|\b(?:give|send)\s+me\b",
    re.IGNORECASE,
)

PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?(\d{10})(?!\d)")
NAME_INTRO_RE = re.compile(r"\b(?:my\s+name\s+is|i\s+am|i'm|name\s*(?:is|[:=-]))\b", re.IGNORECASE)
DATE_RE = re.compile(
    r"\b(?:today|tomorrow|day\s+after\s+tomorrow|yesterday|monday|tuesday|wednesday|"
    r"thursday|friday|saturday|sunday|\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?)\b",
    re.IGNORECASE,
)
WEIGHT_OR_QUANTITY_RE = re.compile(
    r"^\s*(?:\d+(?:\.\d+)?)\s*(?:kg|kgs|g|gm|gms|grams?|pcs?|pieces?|dozen|boxes?|box)\s*$",
    re.IGNORECASE,
)
BARE_NUMBER_RE = re.compile(r"^\s*(\d{1,3})\s*$")
YES_NO_RE = re.compile(
    r"^(?:yes|yeah|yep|ya|no|nope|ok|okay|sure|fine|correct|right|"
    r"sounds\s+good|that'?s\s+right|please\s+do|go\s+ahead|perfect|please)\b",
    re.IGNORECASE,
)
GENERAL_RE = re.compile(
    r"\b(?:delivery\s+(?:fee|charge|charges|cost)|do\s+you\s+deliver|delivery\s+area|"
    r"opening\s+hours|timings?|open|closed|located|location|address|contact|"
    r"phone\s+number|email|payment|upi|cod|cash|who\s+are\s+you|what\s+can\s+you\s+do)\b",
    re.IGNORECASE,
)
UNRELATED_RE = re.compile(
    r"\b(?:weather|news|sports?|cricket|football|movie|music|joke|poem|story|"
    r"code|program|math|politics|stock|bitcoin|homework)\b",
    re.IGNORECASE,
)
NAME_STOPWORDS = {
    "yes",
    "yeah",
    "yep",
    "no",
    "nope",
    "ok",
    "okay",
    "sure",
    "fine",
    "correct",
    "right",
    "thanks",
    "please",
    "today",
    "tomorrow",
    "yesterday",
    "pickup",
    "delivery",
    "deliver",
    "hello",
    "hi",
    "hey",
    "the",
    "a",
    "an",
    "this",
    "that",
    "it",
    "menu",
    "price",
    "cost",
}


def last_assistant_message(messages: list[dict[str, object]] | None) -> str | None:
    """Return the most recent assistant reply in a stored conversation."""
    for entry in reversed(messages or []):
        if not isinstance(entry, dict):
            continue
        if entry.get("role") == "assistant" and entry.get("content"):
            return str(entry["content"])
    return None


def _has_order_entity(text: str, lower: str) -> bool:
    if PHONE_RE.search(text) or NAME_INTRO_RE.search(text):
        return True
    if not ORDER_NOUN_RE.search(text):
        return False
    if ORDER_VERB_RE.search(text):
        return True
    # A bare product/phrase such as "black forest" or "2 cookies" is an order
    # signal unless it is phrased as a menu question (handled before this).
    if re.search(
        r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
        r"fifteen|twenty)\b",
        lower,
    ):
        return True
    if "?" not in text and len(lower.split()) <= 6:
        return True
    return False


def looks_like_person_name(text: str, lower: str) -> bool:
    cleaned = text.strip(" .,!?\n")
    if not cleaned or "?" in cleaned:
        return False
    if not re.fullmatch(r"[A-Za-z][A-Za-z.'\- ]{0,50}", cleaned):
        return False
    words = [word.strip(".'-").lower() for word in cleaned.split()]
    if not words or len(words) > 4:
        return False
    if any(word in NAME_STOPWORDS for word in words):
        return False
    if ORDER_NOUN_RE.search(cleaned) or DATE_RE.search(cleaned):
        return False
    if re.search(r"\b(?:what|why|how|when|where|who|which)\b", lower):
        return False
    return True


def _is_question(lower: str) -> bool:
    return "?" in lower or bool(
        re.match(r"^(?:what|why|how|when|where|who|which|can|could|do|does|is|are|will|would)\b", lower)
    )


def classify_intent(
    message: str,
    *,
    draft: dict[str, object] | None = None,
    missing_fields: list[str] | None = None,
    last_assistant: str | None = None,
    has_proposal: bool = False,
) -> Intent:
    """Classify a customer message, using the current order state as context."""
    text = message.strip()
    lower = text.lower()
    if not lower:
        return "ambiguous"

    has_context = bool(draft) or bool(missing_fields) or bool(has_proposal) or bool(last_assistant)

    # Action requests must win over greetings/answers, otherwise "cancel my
    # order" or "what is my order" would be treated as chit-chat.
    if re.match(r"^\s*(?:please\s+)?(?:cancel|never\s*mind|forget\s+it|stop)\s*[.!]*\s*$", lower):
        return "cancellation"
    if CANCEL_RE.search(text):
        return "cancellation"
    if ORDER_STATUS_RE.search(text):
        return "order_status"

    if has_context and CORRECTION_RE.search(text):
        return "correction"
    if has_context and re.match(r"^\s*(?:also\s+)?add\b", lower):
        return "correction"

    # A message that already carries a phone number or an explicit name intro is
    # an order message, even if a product name happens to contain a menu word
    # such as "price".
    if PHONE_RE.search(text) or NAME_INTRO_RE.search(text):
        return "order_answer" if has_context else "order_request"

    # An explicit buying phrase ("I want a black forest cake") should win even
    # if the message also mentions a price, but a pure information request such
    # as "I'd like to know your cake prices" should stay a catalogue question.
    if ORDER_VERB_RE.search(text) and ORDER_NOUN_RE.search(text):
        if re.search(r"\d", text) or not CATALOGUE_RE.search(text):
            return "order_answer" if has_context else "order_request"

    if CATALOGUE_RE.search(text):
        return "catalogue"

    if GREETING_RE.match(text):
        return "greeting"
    if THANKS_RE.match(text):
        return "thanks"

    if _has_order_entity(text, lower):
        return "order_answer" if has_context else "order_request"

    awaiting_answer = has_context and last_assistant is not None
    if awaiting_answer and not _is_question(lower):
        if (
            PHONE_RE.search(text)
            or WEIGHT_OR_QUANTITY_RE.match(text)
            or BARE_NUMBER_RE.match(text)
            or YES_NO_RE.match(text)
            or DATE_RE.search(text)
            or ORDER_NOUN_RE.search(text)
            or ("customer_name" in (missing_fields or []) and looks_like_person_name(text, lower))
        ):
            return "order_answer"
        # A short contextual reply such as "same as before" is still best
        # interpreted with history rather than as a new topic.
        if len(lower.split()) <= 4:
            return "order_answer"

    if GENERAL_RE.search(text):
        return "general"
    if UNRELATED_RE.search(text):
        return "unrelated"

    if _is_question(lower):
        return "ambiguous"
    if len(lower.split()) <= 4:
        return "ambiguous"
    return "unrelated"

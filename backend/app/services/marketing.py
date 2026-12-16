from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Product
from app.schemas import MarketingPreviewOut


TONE_OPENERS = {
    "warm": "Freshly baked and ready for your table",
    "playful": "Something sweet just came out of the oven",
    "professional": "Fresh from the Dessert Groove kitchen",
}

PLATFORM_NOTES = {
    "instagram": "Order ahead on WhatsApp. Small-batch, made fresh in Pune.",
    "whatsapp": "Reply here to pre-order. Freshly baked in small batches.",
    "facebook": "Pre-order with us on WhatsApp. Each batch is baked fresh in Pune.",
}


def _first_sentence(text: str, limit: int = 120) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return ""
    sentence = re.split(r"(?<=[.!?])\s", cleaned)[0]
    if len(sentence) > limit:
        sentence = sentence[: limit - 1].rstrip() + "…"
    return sentence


def _select_products(db: Session, product_ids: list[str]) -> list[Product]:
    if product_ids:
        rows = db.scalars(
            select(Product)
            .options(joinedload(Product.category))
            .where(
                Product.slug.in_(product_ids),
                Product.archived_at.is_(None),
                Product.is_available.is_(True),
            )
        ).all()
        by_slug = {row.slug: row for row in rows}
        return [by_slug[slug] for slug in product_ids if slug in by_slug]

    featured = db.scalars(
        select(Product)
        .options(joinedload(Product.category))
        .where(
            Product.archived_at.is_(None),
            Product.is_available.is_(True),
            Product.is_featured.is_(True),
        )
        .order_by(Product.sort_order, Product.name)
        .limit(3)
    ).all()
    if featured:
        return list(featured)
    return list(
        db.scalars(
            select(Product)
            .options(joinedload(Product.category))
            .where(Product.archived_at.is_(None), Product.is_available.is_(True))
            .order_by(Product.sort_order, Product.name)
            .limit(3)
        ).all()
    )


def generate_marketing_preview(
    db: Session,
    *,
    product_ids: list[str] | None = None,
    platform: str = "instagram",
    tone: str = "warm",
) -> MarketingPreviewOut:
    """Build a grounded promotional draft from live catalogue rows.

    This is deliberately a deterministic template, not an LLM call. Every name,
    price, and description below comes from the database.
    """
    products = _select_products(db, product_ids or [])
    platform = platform if platform in PLATFORM_NOTES else "instagram"
    tone = tone if tone in TONE_OPENERS else "warm"
    names = [product.name for product in products]
    opener = TONE_OPENERS[tone]

    if not products:
        return MarketingPreviewOut(
            title="No products available",
            body="Add available products to the catalogue before generating promotional content.",
            platform=platform,
            tone=tone,
        )

    lines: list[str] = [f"{opener}:"]
    for product in products:
        detail = _first_sentence(product.description)
        price_line = f"{product.name} — ₹{product.price_paise // 100} / {product.unit}"
        if detail:
            price_line += f". {detail}"
        lines.append(price_line)

    lines.append(PLATFORM_NOTES[platform])
    body = "\n\n".join(lines)
    title = f"{names[0]}" if len(names) == 1 else f"{len(names)} favourites from the bakery"

    hashtags = "#DessertGroove #PuneBakery #ArtisanBaking"
    if products[0].category is not None:
        category_tag = re.sub(r"[^A-Za-z0-9]", "", products[0].category.name.title())
        if category_tag:
            hashtags += f" #{category_tag}"

    return MarketingPreviewOut(
        title=title,
        body=body,
        hashtags=hashtags,
        platform=platform,
        tone=tone,
        productNames=names,
    )

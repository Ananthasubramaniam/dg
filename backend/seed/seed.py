from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import BACKEND_DIR, REPO_DIR, settings
from app.core.security import hash_password, verify_password
from app.models import AdminUser, Category, Product


SEED_DIR = BACKEND_DIR / "seed"
SEED_FILE = SEED_DIR / "catalogue.json"
PUBLIC_IMAGES = REPO_DIR / "public" / "images"
MENU_TS = REPO_DIR / "src" / "data" / "menu.ts"

CATEGORY_PATTERN = re.compile(
    r"\{\s*id:\s*'([^']+)',\s*name:\s*'([^']+)',\s*icon:\s*'([^']+)'"
    r"(?:,\s*note:\s*'([^']*)')?\s*\}",
    re.S,
)
ITEM_PATTERN = re.compile(
    r"\{\s*id:\s*'([^']+)',\s*name:\s*'([^']+)',\s*category:\s*'([^']+)',\s*"
    r"price:\s*(\d+),\s*unit:\s*'([^']+)',\s*description:\s*'(.*?)',\s*"
    r"image:\s*'([^']*)',\s*isFeatured:\s*(true|false)\s*\}",
    re.S,
)
CHOCOLATE_CAKE_IDS = {
    "cake-black-forest",
    "cake-chocolate-ganache",
    "cake-chocolate-mousse",
    "cake-cookie-cream",
    "cake-chocolate-orange",
    "cake-chocolate-tit-bits",
    "cake-irish-cream",
}


def _image_lookup() -> dict[str, str]:
    if not PUBLIC_IMAGES.exists():
        return {}
    return {f"/images/{p.name}".lower(): f"/images/{p.name}" for p in PUBLIC_IMAGES.iterdir() if p.is_file()}


def build_catalogue_data() -> dict[str, Any]:
    text = MENU_TS.read_text(encoding="utf-8")
    images = _image_lookup()
    categories = [
        {
            "slug": match.group(1),
            "name": match.group(2),
            "icon": match.group(3),
            "note": match.group(4),
        }
        for match in CATEGORY_PATTERN.finditer(text)
    ]
    products = []
    for sort_order, match in enumerate(ITEM_PATTERN.finditer(text)):
        category = match.group(3)
        raw_image = match.group(7).strip()
        image = images.get(raw_image.lower()) if raw_image else None
        subcategory = None
        if category == "cakes":
            subcategory = "Chocolate Cakes" if match.group(1) in CHOCOLATE_CAKE_IDS else "Classic & Fruit Cakes"
        products.append(
            {
                "slug": match.group(1),
                "name": match.group(2),
                "category": category,
                "price": int(match.group(4)),
                "unit": match.group(5),
                "description": match.group(6).replace("\\'", "'"),
                "image": image,
                "subcategory": subcategory,
                "isFeatured": match.group(8) == "true",
                "sortOrder": sort_order,
            }
        )
    return {"categories": categories, "products": products}


def write_catalogue_json() -> dict[str, Any]:
    data = build_catalogue_data()
    SEED_DIR.mkdir(parents=True, exist_ok=True)
    SEED_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data


def load_seed_data() -> dict[str, Any]:
    if not SEED_FILE.exists():
        return write_catalogue_json()
    return json.loads(SEED_FILE.read_text(encoding="utf-8"))


def seed_database(db: Session) -> None:
    if settings.auto_seed and (db.scalar(select(func.count(Category.id))) or 0) == 0:
        data = load_seed_data()
        categories: dict[str, Category] = {}
        for index, row in enumerate(data["categories"]):
            category = Category(
                slug=row["slug"],
                name=row["name"],
                icon=row.get("icon") or "🍰",
                note=row.get("note"),
                sort_order=index,
            )
            db.add(category)
            categories[row["slug"]] = category
        db.flush()
        for row in data["products"]:
            category = categories.get(row["category"])
            if not category:
                continue
            db.add(
                Product(
                    slug=row["slug"],
                    category_id=category.id,
                    name=row["name"],
                    description=row.get("description") or "",
                    price_paise=int(row["price"]) * 100,
                    unit=row.get("unit") or "Pc",
                    image_url=row.get("image"),
                    image_alt=row["name"],
                    subcategory=row.get("subcategory"),
                    is_available=True,
                    is_featured=bool(row.get("isFeatured")),
                    sort_order=int(row.get("sortOrder", 0)),
                )
            )
        db.commit()

    owner = db.scalar(select(AdminUser).where(AdminUser.email == settings.admin_email.lower()))
    if not owner:
        db.add(
            AdminUser(
                email=settings.admin_email.lower(),
                name=settings.admin_name,
                password_hash=hash_password(settings.admin_password),
            )
        )
        db.commit()
    elif settings.environment.lower() != "production" and not verify_password(
        settings.admin_password, owner.password_hash
    ):
        # Outside production the environment file is the source of truth for the
        # demo owner account. This keeps a changed ADMIN_PASSWORD from locking the
        # owner out with "Invalid email or password" on the next restart.
        owner.password_hash = hash_password(settings.admin_password)
        db.commit()


if __name__ == "__main__":
    data = write_catalogue_json()
    print(f"Wrote {SEED_FILE} with {len(data['categories'])} categories and {len(data['products'])} products")

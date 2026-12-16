import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_admin
from app.db.session import get_db
from app.models import AdminUser, Category, Product, utcnow
from app.schemas import (
    CategoryOut,
    ProductCreate,
    ProductOut,
    ProductPatch,
)
from app.services.catalogue import (
    category_to_out,
    get_category_by_slug,
    get_product_by_slug,
    list_all_products,
    list_categories,
    product_to_out,
)
from app.services.storage import save_product_image


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(get_current_admin)])


def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-") or f"item-{uuid.uuid4().hex[:6]}"


def _ensure_unique_slug(db: Session, slug: str, current_id: int | None = None) -> str:
    candidate = slug
    index = 2
    while True:
        existing = db.scalar(select(Product).where(Product.slug == candidate))
        if not existing or existing.id == current_id:
            return candidate
        candidate = f"{slug}-{index}"
        index += 1


# API field name -> ORM column name for fields that map straight through.
_PRODUCT_FIELD_MAP = {
    "name": "name",
    "unit": "unit",
    "description": "description",
    "subcategory": "subcategory",
    "isAvailable": "is_available",
    "isFeatured": "is_featured",
    "sortOrder": "sort_order",
}

# Explicit nulls on these fields would violate the database's NOT NULL columns
# or silently erase a required value, so reject them with a 4xx instead of 500.
_NON_NULLABLE_PATCH_FIELDS = {
    "name",
    "category",
    "price",
    "unit",
    "description",
    "isAvailable",
    "isFeatured",
    "sortOrder",
}


def _apply_product_fields(db: Session, product: Product, payload: ProductPatch) -> None:
    data = payload.model_dump(exclude_unset=True)
    for field in _NON_NULLABLE_PATCH_FIELDS & set(data):
        if data[field] is None:
            raise HTTPException(status_code=422, detail=f"{field} cannot be null")

    if "category" in data:
        category = get_category_by_slug(db, data.pop("category"))
        if not category:
            raise HTTPException(status_code=400, detail="Unknown category")
        product.category_id = category.id
    if "price" in data:
        product.price_paise = data.pop("price") * 100
    if "image" in data:
        product.image_url = data.pop("image") or None
    for field, value in data.items():
        setattr(product, _PRODUCT_FIELD_MAP.get(field, field), value)


@router.get("/categories", response_model=list[CategoryOut])
def admin_categories(db: Session = Depends(get_db)) -> list[CategoryOut]:
    return [category_to_out(c) for c in list_categories(db, include_inactive=True)]


@router.get("/products", response_model=list[ProductOut])
def admin_products(
    q: str | None = Query(default=None),
    category: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[ProductOut]:
    products = list_all_products(db, include_archived=include_archived)
    if q:
        needle = q.strip().lower()
        products = [
            p for p in products if needle in p.name.lower() or needle in p.slug.lower()
        ]
    if category:
        products = [p for p in products if p.category.slug == category]
    return [product_to_out(p) for p in products]


@router.post("/products", response_model=ProductOut, status_code=201)
def create_product(payload: ProductCreate, db: Session = Depends(get_db)) -> ProductOut:
    category = get_category_by_slug(db, payload.category)
    if not category:
        raise HTTPException(status_code=400, detail="Unknown category")
    slug = _ensure_unique_slug(db, payload.slug or slugify(payload.name))
    product = Product(
        slug=slug,
        category_id=category.id,
        name=payload.name,
        description=payload.description,
        price_paise=payload.price * 100,
        unit=payload.unit,
        image_url=payload.image or None,
        subcategory=payload.subcategory,
        is_available=payload.isAvailable,
        is_featured=payload.isFeatured,
        sort_order=payload.sortOrder,
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return product_to_out(get_product_by_slug(db, product.slug))


@router.patch("/products/{slug}", response_model=ProductOut)
def update_product(slug: str, payload: ProductPatch, db: Session = Depends(get_db)) -> ProductOut:
    product = get_product_by_slug(db, slug)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    _apply_product_fields(db, product, payload)
    product.updated_at = utcnow()
    db.commit()
    db.refresh(product)
    return product_to_out(get_product_by_slug(db, product.slug))


@router.delete("/products/{slug}", response_model=ProductOut)
def archive_product(slug: str, db: Session = Depends(get_db)) -> ProductOut:
    product = get_product_by_slug(db, slug)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    product.archived_at = utcnow()
    product.is_available = False
    db.commit()
    return product_to_out(get_product_by_slug(db, product.slug))


@router.post("/products/{slug}/image", response_model=ProductOut)
async def upload_product_image(
    slug: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> ProductOut:
    product = get_product_by_slug(db, slug)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    image_url, image_key = await save_product_image(file)
    product.image_url = image_url
    product.image_key = image_key
    product.updated_at = utcnow()
    db.commit()
    return product_to_out(get_product_by_slug(db, product.slug))

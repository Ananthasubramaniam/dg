from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Category, Product
from app.schemas import CatalogueOut, CategoryOut, ProductOut


PLACEHOLDER_IMAGE = "/images/placeholder.svg"


def product_image(product: Product) -> str:
    return product.image_url or PLACEHOLDER_IMAGE


def category_to_out(category: Category) -> CategoryOut:
    return CategoryOut(
        id=category.slug,
        slug=category.slug,
        name=category.name,
        icon=category.icon,
        note=category.note,
        sortOrder=category.sort_order,
    )


def product_to_out(product: Product) -> ProductOut:
    return ProductOut(
        id=product.slug,
        slug=product.slug,
        name=product.name,
        category=product.category.slug,
        categoryName=product.category.name,
        price=product.price_paise // 100,
        unit=product.unit,
        description=product.description,
        image=product_image(product),
        imageKey=product.image_key,
        imageAlt=product.image_alt,
        subcategory=product.subcategory,
        isAvailable=product.is_available,
        isFeatured=product.is_featured,
        sortOrder=product.sort_order,
        updatedAt=product.updated_at,
    )


def list_categories(db: Session, include_inactive: bool = False) -> list[Category]:
    stmt = select(Category).order_by(Category.sort_order, Category.name)
    if not include_inactive:
        stmt = stmt.where(Category.is_active.is_(True))
    return list(db.scalars(stmt).all())


def list_available_products(db: Session, category: str | None = None) -> list[Product]:
    stmt = (
        select(Product)
        .options(joinedload(Product.category))
        .where(Product.archived_at.is_(None), Product.is_available.is_(True))
        .order_by(Product.sort_order, Product.name)
    )
    if category:
        stmt = stmt.join(Product.category).where(Category.slug == category)
    return list(db.scalars(stmt).unique().all())


def list_all_products(db: Session, include_archived: bool = False) -> list[Product]:
    stmt = (
        select(Product)
        .options(joinedload(Product.category))
        .order_by(Product.sort_order, Product.name)
    )
    if not include_archived:
        stmt = stmt.where(Product.archived_at.is_(None))
    return list(db.scalars(stmt).unique().all())


def get_product_by_slug(db: Session, slug: str) -> Product | None:
    return db.scalar(
        select(Product).options(joinedload(Product.category)).where(Product.slug == slug)
    )


def get_category_by_slug(db: Session, slug: str) -> Category | None:
    return db.scalar(select(Category).where(Category.slug == slug))


def build_catalogue(db: Session) -> CatalogueOut:
    categories = list_categories(db)
    products = list_available_products(db)
    return CatalogueOut(
        categories=[category_to_out(c) for c in categories],
        products=[product_to_out(p) for p in products],
        generatedAt=datetime.now(timezone.utc),
    )

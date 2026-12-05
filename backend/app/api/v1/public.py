from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas import CatalogueOut, OrderOut, ProductOut, PublicOrderRequest
from app.services.catalogue import build_catalogue, get_product_by_slug, product_to_out
from app.services.orders import OrderError, create_order, order_to_out


router = APIRouter(prefix="/public", tags=["public"])


@router.get("/catalogue", response_model=CatalogueOut)
def catalogue(db: Session = Depends(get_db)) -> CatalogueOut:
    return build_catalogue(db)


@router.get("/products/{slug}", response_model=ProductOut)
def product(slug: str, db: Session = Depends(get_db)) -> ProductOut:
    item = get_product_by_slug(db, slug)
    if not item or item.archived_at is not None or not item.is_available:
        raise HTTPException(status_code=404, detail="Product not found")
    return product_to_out(item)


@router.post("/order-requests", response_model=OrderOut, status_code=201)
def create_public_order_request(payload: PublicOrderRequest, db: Session = Depends(get_db)) -> OrderOut:
    if any(not item.product_id for item in payload.items):
        raise HTTPException(
            status_code=400,
            detail="Custom items must be created by the bakery owner. Website orders use catalogue products only.",
        )
    try:
        order = create_order(db, payload, source="website", status="pending_confirmation", actor_type="customer")
    except OrderError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return order_to_out(order)

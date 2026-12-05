from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_admin
from app.db.session import get_db
from app.models import AdminUser, Customer, Order
from app.schemas import (
    CustomerOut,
    DashboardSummary,
    OrderCreate,
    OrderListOut,
    OrderOut,
    OrderStatusRequest,
    PaymentCreate,
    PaymentOut,
)
from app.services.analytics import dashboard_summary
from app.services.orders import (
    OrderError,
    create_order,
    get_order,
    list_orders,
    order_to_out,
    payment_to_out,
    record_payment,
    transition_order,
)


router = APIRouter(prefix="/admin", tags=["admin-orders"], dependencies=[Depends(get_current_admin)])


@router.get("/dashboard/summary", response_model=DashboardSummary)
def summary(db: Session = Depends(get_db)) -> DashboardSummary:
    return dashboard_summary(db)


@router.get("/customers", response_model=list[CustomerOut])
def customers(
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[CustomerOut]:
    stmt = select(Customer).order_by(Customer.created_at.desc())
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where((Customer.name.ilike(like)) | (Customer.phone.ilike(like)))
    return [
        CustomerOut(
            id=c.id,
            name=c.name,
            phone=c.phone,
            email=c.email,
            notes=c.notes,
            createdAt=c.created_at,
        )
        for c in db.scalars(stmt).all()
    ]


@router.get("/orders", response_model=OrderListOut)
def orders(
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    delivery_from: datetime | None = Query(default=None),
    delivery_to: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
) -> OrderListOut:
    rows = list_orders(
        db,
        status=status,
        q=q,
        delivery_from=delivery_from,
        delivery_to=delivery_to,
    )
    return OrderListOut(orders=[order_to_out(o) for o in rows], total=len(rows))


@router.post("/orders", response_model=OrderOut, status_code=201)
def create_manual_order(
    payload: OrderCreate,
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> OrderOut:
    try:
        order = create_order(
            db,
            payload,
            source=payload.source,
            status=payload.status,
            actor_type="owner",
            actor_user_id=user.id,
        )
    except OrderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return order_to_out(get_order(db, order.id))


@router.get("/orders/{order_id}", response_model=OrderOut)
def order_detail(order_id: int, db: Session = Depends(get_db)) -> OrderOut:
    order = get_order(db, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order_to_out(order)


@router.post("/orders/{order_id}/status", response_model=OrderOut)
def change_status(
    order_id: int,
    payload: OrderStatusRequest,
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> OrderOut:
    order = get_order(db, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    try:
        transition_order(db, order, payload.status, user.id)
    except OrderError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return order_to_out(get_order(db, order.id))


@router.post("/orders/{order_id}/payments", response_model=PaymentOut, status_code=201)
def add_payment(
    order_id: int,
    payload: PaymentCreate,
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> PaymentOut:
    order = get_order(db, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    try:
        payment = record_payment(db, order, payload, user.id)
    except OrderError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return payment_to_out(payment)

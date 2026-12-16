from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.security import normalise_phone
from app.models import Customer, Order, OrderEvent, OrderItem, Payment, Product, utcnow
from app.schemas import (
    CustomerOut,
    OrderCreate,
    OrderItemOut,
    OrderOut,
    PaymentCreate,
    PaymentOut,
    PublicOrderRequest,
)


class OrderError(ValueError):
    pass


ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"pending_confirmation", "cancelled"},
    "pending_confirmation": {"confirmed", "cancelled", "draft"},
    "confirmed": {"in_production", "cancelled"},
    "in_production": {"ready", "cancelled"},
    "ready": {"out_for_delivery", "delivered", "cancelled"},
    "out_for_delivery": {"delivered", "cancelled"},
    "delivered": set(),
    "cancelled": set(),
}


def money(paise: int) -> int:
    return paise // 100


def _order_number(db: Session) -> str:
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    prefix = f"DG-{day}-"
    count = len(db.scalars(select(Order.id).where(Order.order_number.like(f"{prefix}%"))).all())
    return f"{prefix}{count + 1:04d}"


def upsert_customer(db: Session, name: str, phone: str, email: str | None = None) -> Customer:
    normalised = normalise_phone(phone)
    customer = db.scalar(select(Customer).where(Customer.phone == normalised))
    if customer:
        customer.name = name or customer.name
        if email:
            customer.email = email
        return customer
    customer = Customer(name=name, phone=normalised, email=email)
    db.add(customer)
    db.flush()
    return customer


def _resolve_items(db: Session, inputs: list[Any]) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    for item in inputs:
        if item.product_id:
            product = db.scalar(
                select(Product).where(
                    Product.slug == item.product_id,
                    Product.archived_at.is_(None),
                    Product.is_available.is_(True),
                )
            )
            if not product:
                raise OrderError(f"Product is unavailable: {item.product_id}")
            lines.append(
                {
                    "product": product,
                    "name": product.name,
                    "unit": product.unit,
                    "quantity": item.quantity,
                    "unit_price_paise": product.price_paise,
                    "customizations": item.customizations,
                    "is_custom": False,
                }
            )
            continue

        if not item.custom_name or not item.custom_unit or item.custom_price is None:
            raise OrderError(
                "Custom items need a name, unit, and owner-entered price. Prices are never invented."
            )
        lines.append(
            {
                "product": None,
                "name": item.custom_name,
                "unit": item.custom_unit,
                "quantity": item.quantity,
                "unit_price_paise": item.custom_price * 100,
                "customizations": item.customizations,
                "is_custom": True,
            }
        )
    return lines


def create_order(
    db: Session,
    payload: PublicOrderRequest | OrderCreate,
    *,
    source: str,
    status: str = "pending_confirmation",
    actor_type: str = "owner",
    actor_user_id: int | None = None,
) -> Order:
    if status not in ALLOWED_TRANSITIONS:
        raise OrderError(f"Unknown order status: {status}")
    customer = upsert_customer(db, payload.customer_name, payload.customer_phone)
    lines = _resolve_items(db, payload.items)
    subtotal = sum(line["unit_price_paise"] * line["quantity"] for line in lines)
    total = subtotal

    order = Order(
        order_number=_order_number(db),
        customer_id=customer.id,
        status=status,
        source=source,
        subtotal_paise=subtotal,
        total_paise=total,
        delivery_type=payload.delivery_type,
        delivery_date=payload.delivery_date,
        delivery_address=payload.delivery_address,
        notes=payload.notes,
        confirmed_at=utcnow() if status == "confirmed" else None,
    )
    db.add(order)
    db.flush()

    for line in lines:
        db.add(
            OrderItem(
                order_id=order.id,
                product_id=line["product"].id if line["product"] else None,
                product_name_snapshot=line["name"],
                unit_snapshot=line["unit"],
                quantity=line["quantity"],
                unit_price_paise=line["unit_price_paise"],
                line_total_paise=line["unit_price_paise"] * line["quantity"],
                customizations=line["customizations"],
                is_custom=line["is_custom"],
            )
        )

    db.add(
        OrderEvent(
            order_id=order.id,
            event_type="order_created",
            to_status=status,
            actor_type=actor_type,
            actor_user_id=actor_user_id,
            metadata_json={"source": source},
        )
    )
    db.commit()
    db.refresh(order)
    return order


def order_paid_paise(order: Order) -> int:
    total = 0
    for payment in order.payments:
        if payment.status == "paid":
            total += payment.amount_paise
        elif payment.status == "refunded":
            total -= payment.amount_paise
    return total


def customer_to_out(customer: Customer) -> CustomerOut:
    return CustomerOut(
        id=customer.id,
        name=customer.name,
        phone=customer.phone,
        email=customer.email,
        notes=customer.notes,
        createdAt=customer.created_at,
    )


def order_to_out(order: Order) -> OrderOut:
    paid = order_paid_paise(order)
    total = order.total_paise
    return OrderOut(
        id=order.id,
        orderNumber=order.order_number,
        status=order.status,
        source=order.source,
        customer=customer_to_out(order.customer),
        items=[
            OrderItemOut(
                id=item.id,
                productId=item.product.slug if item.product else None,
                name=item.product_name_snapshot,
                unit=item.unit_snapshot,
                quantity=item.quantity,
                unitPrice=money(item.unit_price_paise),
                lineTotal=money(item.line_total_paise),
                customizations=item.customizations,
                isCustom=item.is_custom,
            )
            for item in order.items
        ],
        subtotal=money(order.subtotal_paise),
        discount=money(order.discount_paise),
        delivery=money(order.delivery_paise),
        total=money(total),
        paidAmount=money(paid),
        balance=money(max(total - paid, 0)),
        deliveryType=order.delivery_type,
        deliveryDate=order.delivery_date,
        deliveryAddress=order.delivery_address,
        notes=order.notes,
        rawIntakeText=order.raw_intake_text,
        createdAt=order.created_at,
        updatedAt=order.updated_at,
        confirmedAt=order.confirmed_at,
    )


def get_order(db: Session, order_id: int) -> Order | None:
    return db.scalar(
        select(Order)
        .options(
            joinedload(Order.customer),
            joinedload(Order.items).joinedload(OrderItem.product),
            joinedload(Order.payments),
            joinedload(Order.events),
        )
        .where(Order.id == order_id)
    )


def list_orders(
    db: Session,
    *,
    status: str | None = None,
    q: str | None = None,
    delivery_from: datetime | None = None,
    delivery_to: datetime | None = None,
) -> list[Order]:
    stmt = (
        select(Order)
        .options(
            joinedload(Order.customer),
            joinedload(Order.items).joinedload(OrderItem.product),
            joinedload(Order.payments),
        )
        .order_by(Order.created_at.desc())
    )
    if status:
        stmt = stmt.where(Order.status == status)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.join(Order.customer).where(
            (Order.order_number.ilike(like))
            | (Customer.name.ilike(like))
            | (Customer.phone.ilike(like))
        )
    if delivery_from:
        stmt = stmt.where(Order.delivery_date >= delivery_from)
    if delivery_to:
        stmt = stmt.where(Order.delivery_date <= delivery_to)
    return list(db.scalars(stmt).unique().all())


def transition_order(db: Session, order: Order, new_status: str, actor_user_id: int | None) -> Order:
    if new_status not in ALLOWED_TRANSITIONS:
        raise OrderError(f"Unknown order status: {new_status}")
    if new_status not in ALLOWED_TRANSITIONS[order.status]:
        raise OrderError(f"Cannot move order from {order.status} to {new_status}")
    previous = order.status
    order.status = new_status
    if new_status == "confirmed":
        order.confirmed_at = utcnow()
    db.add(
        OrderEvent(
            order_id=order.id,
            event_type="status_changed",
            from_status=previous,
            to_status=new_status,
            actor_type="owner",
            actor_user_id=actor_user_id,
        )
    )
    db.commit()
    db.refresh(order)
    return order


def record_payment(db: Session, order: Order, payload: PaymentCreate, actor_user_id: int | None) -> Payment:
    if order.status == "cancelled":
        raise OrderError("Cannot record a payment against a cancelled order")
    if payload.status == "paid":
        already_paid = order_paid_paise(order)
        if already_paid + payload.amount * 100 > order.total_paise:
            raise OrderError("Payment would exceed the order total")
    payment = Payment(
        order_id=order.id,
        amount_paise=payload.amount * 100,
        method=payload.method,
        status=payload.status,
        reference=payload.reference,
        paid_at=utcnow() if payload.status == "paid" else None,
        notes=payload.notes,
        created_by=actor_user_id,
    )
    db.add(payment)
    db.add(
        OrderEvent(
            order_id=order.id,
            event_type="payment_recorded",
            actor_type="owner",
            actor_user_id=actor_user_id,
            metadata_json={"amount": payload.amount, "status": payload.status, "method": payload.method},
        )
    )
    db.commit()
    db.refresh(payment)
    return payment


def payment_to_out(payment: Payment) -> PaymentOut:
    return PaymentOut(
        id=payment.id,
        amount=money(payment.amount_paise),
        method=payment.method,
        status=payment.status,
        reference=payment.reference,
        paidAt=payment.paid_at,
        notes=payment.notes,
    )

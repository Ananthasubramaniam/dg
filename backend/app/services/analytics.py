from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Order, OrderEvent, OrderItem, PendingAction
from app.schemas import (
    ActivityOut,
    DailyRevenueOut,
    DashboardSummary,
    PopularProductOut,
    StatusCountOut,
)
from app.services.orders import order_paid_paise


INDIA_TZ = ZoneInfo("Asia/Kolkata")


def _india_day_bounds() -> tuple[datetime, datetime]:
    now = datetime.now(INDIA_TZ)
    start = datetime.combine(now.date(), time.min, tzinfo=INDIA_TZ)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def popular_products(db: Session, limit: int = 5) -> list[PopularProductOut]:
    """Aggregate real order lines from non-cancelled orders into a best-seller list."""
    items = list(
        db.scalars(
            select(OrderItem)
            .options(joinedload(OrderItem.product))
            .join(Order, Order.id == OrderItem.order_id)
            .where(Order.status != "cancelled")
        ).all()
    )
    totals: dict[tuple[str, str | None], dict[str, object]] = {}
    for item in items:
        key = (item.product_name_snapshot, item.product.slug if item.product else None)
        entry = totals.setdefault(
            key,
            {"quantity": 0, "revenue": 0},
        )
        entry["quantity"] = int(entry["quantity"]) + item.quantity  # type: ignore[arg-type]
        entry["revenue"] = int(entry["revenue"]) + item.line_total_paise  # type: ignore[arg-type]

    ranked = sorted(
        totals.items(),
        key=lambda pair: (-int(pair[1]["revenue"]), -int(pair[1]["quantity"]), pair[0][0]),
    )
    return [
        PopularProductOut(
            productId=product_id,
            name=name,
            quantity=int(values["quantity"]),
            revenue=int(values["revenue"]) // 100,
        )
        for (name, product_id), values in ranked[: max(1, min(limit, 20))]
    ]


def business_activity(db: Session, limit: int = 8) -> list[ActivityOut]:
    """Build a genuine activity feed from order events and pending proposals."""
    events = list(
        db.scalars(
            select(OrderEvent)
            .options(
                joinedload(OrderEvent.order).joinedload(Order.customer),
            )
            .order_by(OrderEvent.created_at.desc())
            .limit(max(1, min(limit, 30)))
        ).all()
    )
    activity: list[ActivityOut] = []
    for event in events:
        order = event.order
        customer = order.customer.name if order and order.customer else "Customer"
        if event.event_type == "order_created":
            title = f"Order {order.order_number} created"
            detail = f"{customer} · ₹{order.total_paise // 100}"
        elif event.event_type == "status_changed":
            title = f"Order {order.order_number} updated"
            detail = (
                f"{customer} · {str(event.from_status or '').replace('_', ' ')} → "
                f"{str(event.to_status or '').replace('_', ' ')}"
            )
        elif event.event_type == "payment_recorded":
            amount = (event.metadata_json or {}).get("amount")
            title = "Payment recorded"
            detail = f"{customer} · ₹{amount}" if amount is not None else customer
        else:
            title = f"Order {order.order_number}"
            detail = customer
        activity.append(
            ActivityOut(
                id=f"event-{event.id}",
                kind=event.event_type,
                title=title,
                detail=detail,
                status=event.to_status or order.status,
                at=event.created_at,
            )
        )

    proposals = list(
        db.scalars(
            select(PendingAction)
            .where(PendingAction.status == "pending")
            .order_by(PendingAction.created_at.desc())
            .limit(5)
        ).all()
    )
    for proposal in proposals:
        payload = proposal.payload or {}
        activity.append(
            ActivityOut(
                id=f"proposal-{proposal.id}",
                kind="proposal_pending",
                title=f"Proposal #{proposal.id} awaiting approval",
                detail=str(payload.get("customer_name") or "Agent proposal"),
                status="pending",
                at=proposal.created_at,
            )
        )

    activity.sort(
        key=lambda entry: _aware(entry.at) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    return activity[: max(1, min(limit, 30))]


def dashboard_summary(db: Session) -> DashboardSummary:
    now = datetime.now(INDIA_TZ)
    today_start, today_end = _india_day_bounds()
    orders = list(db.scalars(select(Order)).all())

    active_orders = [o for o in orders if o.status != "cancelled"]
    today_orders = [
        o for o in active_orders if o.created_at and today_start <= _aware(o.created_at) < today_end
    ]
    pending = [o for o in orders if o.status == "pending_confirmation"]
    completed = [o for o in orders if o.status == "delivered"]
    upcoming = [
        o
        for o in active_orders
        if o.delivery_date
        and _aware(o.delivery_date) >= now
        and o.status not in {"delivered", "cancelled"}
    ]
    booked = sum(o.total_paise for o in active_orders)
    # Paid payments increase collected revenue; refunds reduce it. Summing at the
    # order level keeps the figure consistent with the amount shown per order.
    collected = sum(order_paid_paise(o) for o in orders)
    outstanding = sum(
        max(o.total_paise - order_paid_paise(o), 0)
        for o in active_orders
    )
    pending_approvals = len(
        db.scalars(select(PendingAction).where(PendingAction.status == "pending")).all()
    )

    return DashboardSummary(
        todayOrders=len(today_orders),
        pendingConfirmation=len(pending),
        upcomingDeliveries=len(upcoming),
        bookedValue=booked // 100,
        collectedRevenue=collected // 100,
        outstanding=outstanding // 100,
        pendingApprovals=pending_approvals,
        totalOrders=len(active_orders),
        completedOrders=len(completed),
        popularProducts=popular_products(db),
    )


def status_breakdown(db: Session) -> list[StatusCountOut]:
    counts: dict[str, int] = {}
    for order in db.scalars(select(Order)).all():
        counts[order.status] = counts.get(order.status, 0) + 1
    order = [
        "pending_confirmation",
        "confirmed",
        "in_production",
        "ready",
        "out_for_delivery",
        "delivered",
        "cancelled",
        "draft",
    ]
    return [
        StatusCountOut(status=status, count=counts[status])
        for status in order
        if counts.get(status)
    ]


def daily_revenue(db: Session, days: int = 7) -> list[DailyRevenueOut]:
    now = datetime.now(INDIA_TZ)
    start_day = now.date() - timedelta(days=max(1, days) - 1)
    buckets: dict[str, dict[str, int]] = {}
    for offset in range(max(1, days)):
        day = start_day + timedelta(days=offset)
        buckets[day.isoformat()] = {"bookedValue": 0, "orders": 0}

    for order in db.scalars(select(Order).where(Order.status != "cancelled")).all():
        created = _aware(order.created_at)
        if not created:
            continue
        local_day = created.astimezone(INDIA_TZ).date().isoformat()
        bucket = buckets.get(local_day)
        if bucket is None:
            continue
        bucket["bookedValue"] += order.total_paise // 100
        bucket["orders"] += 1

    return [
        DailyRevenueOut(date=day, bookedValue=values["bookedValue"], orders=values["orders"])
        for day, values in buckets.items()
    ]

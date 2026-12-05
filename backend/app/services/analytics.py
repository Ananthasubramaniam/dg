from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, Payment, PendingAction
from app.schemas import DashboardSummary


INDIA_TZ = ZoneInfo("Asia/Kolkata")


def _india_day_bounds() -> tuple[datetime, datetime]:
    now = datetime.now(INDIA_TZ)
    start = datetime.combine(now.date(), time.min, tzinfo=INDIA_TZ)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def dashboard_summary(db: Session) -> DashboardSummary:
    now = datetime.now(INDIA_TZ)
    today_start, today_end = _india_day_bounds()
    orders = list(db.scalars(select(Order)).all())
    payments = list(db.scalars(select(Payment).where(Payment.status == "paid")).all())

    active_orders = [o for o in orders if o.status != "cancelled"]
    today_orders = [
        o for o in active_orders if o.created_at and today_start <= _aware(o.created_at) < today_end
    ]
    pending = [o for o in orders if o.status == "pending_confirmation"]
    upcoming = [
        o
        for o in active_orders
        if o.delivery_date
        and _aware(o.delivery_date) >= now
        and o.status not in {"delivered", "cancelled"}
    ]
    booked = sum(o.total_paise for o in active_orders)
    collected = sum(p.amount_paise for p in payments)
    outstanding = sum(
        max(o.total_paise - sum(p.amount_paise for p in o.payments if p.status == "paid"), 0)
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
    )


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value

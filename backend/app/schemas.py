from datetime import datetime, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.security import normalise_phone


INDIA_TZ = ZoneInfo("Asia/Kolkata")


ORDER_STATUSES = (
    "draft",
    "pending_confirmation",
    "confirmed",
    "in_production",
    "ready",
    "out_for_delivery",
    "delivered",
    "cancelled",
)
PAYMENT_STATUSES = ("pending", "paid", "failed", "refunded")
ORDER_SOURCES = ("manual", "website", "whatsapp", "voice", "agent")


class CategoryOut(BaseModel):
    id: str
    slug: str
    name: str
    icon: str
    note: str | None = None
    sortOrder: int = 0


class ProductOut(BaseModel):
    id: str
    slug: str
    name: str
    category: str
    categoryName: str
    price: int
    unit: str
    description: str
    image: str
    imageKey: str | None = None
    imageAlt: str | None = None
    subcategory: str | None = None
    isAvailable: bool = True
    isFeatured: bool = False
    sortOrder: int = 0
    updatedAt: datetime | None = None


class CatalogueOut(BaseModel):
    categories: list[CategoryOut]
    products: list[ProductOut]
    generatedAt: datetime


class LoginRequest(BaseModel):
    email: str
    password: str


class AdminOut(BaseModel):
    id: int
    email: str
    name: str


class ProductCreate(BaseModel):
    slug: str | None = None
    name: str = Field(min_length=1, max_length=180)
    category: str = Field(min_length=1, max_length=80)
    price: int = Field(ge=0, description="Price in whole Indian rupees")
    unit: str = Field(default="Pc", min_length=1, max_length=60)
    description: str = ""
    image: str | None = None
    subcategory: str | None = None
    isAvailable: bool = True
    isFeatured: bool = False
    sortOrder: int = 0


class ProductPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=180)
    category: str | None = Field(default=None, min_length=1, max_length=80)
    price: int | None = Field(default=None, ge=0)
    unit: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = None
    image: str | None = None
    subcategory: str | None = None
    isAvailable: bool | None = None
    isFeatured: bool | None = None
    sortOrder: int | None = None


class OrderItemInput(BaseModel):
    product_id: str | None = None
    quantity: int = Field(ge=1, le=999)
    custom_name: str | None = Field(default=None, max_length=180)
    custom_unit: str | None = Field(default=None, max_length=60)
    custom_price: int | None = Field(default=None, ge=0)
    customizations: str | None = None


class PublicOrderRequest(BaseModel):
    customer_name: str = Field(min_length=1, max_length=180)
    customer_phone: str = Field(min_length=5, max_length=32)
    items: list[OrderItemInput] = Field(min_length=1)
    delivery_type: Literal["pickup", "delivery"] = "pickup"
    delivery_date: datetime | None = None
    delivery_address: str | None = None
    notes: str | None = None

    @field_validator("customer_phone")
    @classmethod
    def _validate_customer_phone(cls, value: str) -> str:
        normalise_phone(value)
        return value

    @field_validator("delivery_address")
    @classmethod
    def _normalise_delivery_address(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _validate_delivery_details(self) -> "PublicOrderRequest":
        if self.delivery_type == "delivery" and not self.delivery_address:
            raise ValueError("A delivery order requires a delivery address")
        if self.delivery_date is not None:
            value = self.delivery_date
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            if value.astimezone(INDIA_TZ).date() < datetime.now(INDIA_TZ).date():
                raise ValueError("Delivery date cannot be in the past")
        return self


class OrderCreate(PublicOrderRequest):
    source: Literal["manual", "website", "whatsapp", "voice", "agent"] = "manual"
    status: Literal["draft", "pending_confirmation", "confirmed"] = "pending_confirmation"


class OrderStatusRequest(BaseModel):
    status: Literal[
        "draft",
        "pending_confirmation",
        "confirmed",
        "in_production",
        "ready",
        "out_for_delivery",
        "delivered",
        "cancelled",
    ]


class PaymentCreate(BaseModel):
    amount: int = Field(gt=0, description="Amount in whole Indian rupees")
    method: Literal["cash", "upi", "card", "bank_transfer", "other"] = "upi"
    status: Literal["pending", "paid", "failed", "refunded"] = "paid"
    reference: str | None = None
    notes: str | None = None


class CustomerOut(BaseModel):
    id: int
    name: str
    phone: str
    email: str | None = None
    notes: str | None = None
    createdAt: datetime | None = None


class PaymentOut(BaseModel):
    id: int
    amount: int
    method: str
    status: str
    reference: str | None = None
    paidAt: datetime | None = None
    notes: str | None = None


class OrderItemOut(BaseModel):
    id: int
    productId: str | None = None
    name: str
    unit: str
    quantity: int
    unitPrice: int
    lineTotal: int
    customizations: str | None = None
    isCustom: bool = False


class OrderOut(BaseModel):
    id: int
    orderNumber: str
    status: str
    source: str
    customer: CustomerOut
    items: list[OrderItemOut]
    subtotal: int
    discount: int
    delivery: int
    total: int
    paidAmount: int
    balance: int
    deliveryType: str
    deliveryDate: datetime | None = None
    deliveryAddress: str | None = None
    notes: str | None = None
    rawIntakeText: str | None = None
    createdAt: datetime | None = None
    updatedAt: datetime | None = None
    confirmedAt: datetime | None = None


class PopularProductOut(BaseModel):
    productId: str | None = None
    name: str
    quantity: int
    revenue: int


class ActivityOut(BaseModel):
    id: str
    kind: str
    title: str
    detail: str
    status: str | None = None
    at: datetime | None = None


class DashboardSummary(BaseModel):
    todayOrders: int
    pendingConfirmation: int
    upcomingDeliveries: int
    bookedValue: int
    collectedRevenue: int
    outstanding: int
    pendingApprovals: int
    totalOrders: int = 0
    completedOrders: int = 0
    popularProducts: list[PopularProductOut] = Field(default_factory=list)


class DashboardOverviewOut(BaseModel):
    summary: DashboardSummary
    recentOrders: list["OrderOut"] = Field(default_factory=list)
    businessActivity: list[ActivityOut] = Field(default_factory=list)
    generatedAt: datetime


class StatusCountOut(BaseModel):
    status: str
    count: int


class DailyRevenueOut(BaseModel):
    date: str
    bookedValue: int
    orders: int


class BusinessInsightsOut(BaseModel):
    summary: DashboardSummary
    popularProducts: list[PopularProductOut] = Field(default_factory=list)
    statusBreakdown: list[StatusCountOut] = Field(default_factory=list)
    dailyRevenue: list[DailyRevenueOut] = Field(default_factory=list)
    businessActivity: list[ActivityOut] = Field(default_factory=list)
    generatedAt: datetime


class ProposalLineOut(BaseModel):
    name: str
    quantity: int
    unit: str = "Pc"
    unitPrice: int = 0
    lineTotal: int = 0
    productId: str | None = None
    customizations: str | None = None
    isCustom: bool = False


class PendingActionOut(BaseModel):
    id: int
    agentName: str
    actionType: str
    payload: dict[str, Any]
    summary: str
    status: str
    missingFields: list[str] = []
    idempotencyKey: str
    createdAt: datetime | None = None
    resolvedAt: datetime | None = None
    rejectionReason: str | None = None

    # Structured, catalogue-resolved preview used by the owner UI. These are
    # derived from the stored payload and live product rows, never invented.
    customerName: str | None = None
    customerPhone: str | None = None
    deliveryType: str | None = None
    deliveryDate: datetime | None = None
    deliveryAddress: str | None = None
    notes: str | None = None
    items: list[ProposalLineOut] = Field(default_factory=list)
    total: int | None = None


class ProposalEdit(BaseModel):
    payload: dict[str, Any]
    summary: str | None = None


class RejectRequest(BaseModel):
    reason: str = ""


class AssistantRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None
    mode: Literal["auto", "orders", "business", "marketing"] = "auto"


class AssistantResponse(BaseModel):
    conversation_id: str
    agent: str
    message: str
    proposal_id: int | None = None
    data: dict[str, Any] | None = None


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    agent: str | None = None
    model: str | None = None
    intent: str | None = None
    toolCalls: list[dict[str, Any]] = Field(default_factory=list)


class ConversationOut(BaseModel):
    conversationId: str
    status: str
    draft: dict[str, Any] = Field(default_factory=dict)
    missingFields: list[str] = Field(default_factory=list)
    proposalId: int | None = None
    messages: list[ChatMessage] = Field(default_factory=list)
    updatedAt: datetime | None = None


class MarketingGenerateRequest(BaseModel):
    productIds: list[str] = Field(default_factory=list)
    platform: Literal["instagram", "whatsapp", "facebook"] = "instagram"
    tone: str = "warm"


class MarketingPreviewOut(BaseModel):
    title: str
    body: str
    hashtags: str | None = None
    platform: str
    tone: str
    productNames: list[str] = Field(default_factory=list)
    generatedBy: str = "deterministic-template"
    disclaimer: str = (
        "Template-based generator using live catalogue data. This is not an autonomous LLM agent."
    )


class MarketingDraftCreate(BaseModel):
    platform: str = "instagram"
    title: str
    body: str
    hashtags: str | None = None
    product_ids: list[str] = []


class MarketingDraftOut(BaseModel):
    id: int
    platform: str
    title: str
    body: str
    hashtags: str | None = None
    status: str
    createdByAgent: str | None = None
    createdAt: datetime | None = None


class ProductImageOut(BaseModel):
    image: str
    imageKey: str | None = None


class HealthOut(BaseModel):
    status: str
    app: str
    environment: str


class MetaOut(BaseModel):
    app: str
    version: str
    timezone: str
    orderStatuses: list[str]
    paymentStatuses: list[str]


class OrderListOut(BaseModel):
    orders: list[OrderOut]
    total: int

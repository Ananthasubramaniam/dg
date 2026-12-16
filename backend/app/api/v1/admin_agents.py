from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.order_tools import approve_pending_order
from app.agents.orchestrator import orchestrator
from app.api.deps import get_current_admin
from app.db.session import get_db
from app.models import AdminUser, AgentRun, MarketingDraft, PendingAction, Product, utcnow
from app.schemas import (
    AssistantRequest,
    AssistantResponse,
    ChatMessage,
    ConversationOut,
    MarketingDraftCreate,
    MarketingDraftOut,
    MarketingGenerateRequest,
    MarketingPreviewOut,
    OrderOut,
    PendingActionOut,
    ProposalEdit,
    ProposalLineOut,
    PublicOrderRequest,
    RejectRequest,
)
from app.services.conversations import (
    catalogue_item_errors,
    catalogue_price_snapshot,
    get_conversation,
    mark_conversation_resolved,
    summarize_draft,
)
from app.services.marketing import generate_marketing_preview
from app.services.orders import get_order, order_to_out


router = APIRouter(prefix="/admin", tags=["admin-agents"], dependencies=[Depends(get_current_admin)])


def _proposal_preview(db: Session, action: PendingAction) -> tuple[list[ProposalLineOut], int]:
    payload = action.payload or {}
    lines: list[ProposalLineOut] = []
    total = 0
    for item in payload.get("items") or []:
        if not isinstance(item, dict):
            continue
        try:
            quantity = max(1, min(int(item.get("quantity", 1)), 999))
        except (TypeError, ValueError):
            quantity = 1
        product_id = item.get("product_id")
        if product_id:
            product = db.scalar(select(Product).where(Product.slug == str(product_id)))
            if not product:
                lines.append(
                    ProposalLineOut(
                        name=str(product_id),
                        quantity=quantity,
                        productId=str(product_id),
                    )
                )
                continue
            line_total = (product.price_paise // 100) * quantity
            total += line_total
            lines.append(
                ProposalLineOut(
                    name=product.name,
                    quantity=quantity,
                    unit=product.unit,
                    unitPrice=product.price_paise // 100,
                    lineTotal=line_total,
                    productId=product.slug,
                    customizations=item.get("customizations"),
                    isCustom=False,
                )
            )
            continue
        if item.get("custom_name"):
            unit_price = int(item.get("custom_price") or 0)
            line_total = unit_price * quantity
            total += line_total
            lines.append(
                ProposalLineOut(
                    name=str(item["custom_name"]),
                    quantity=quantity,
                    unit=str(item.get("custom_unit") or "Pc"),
                    unitPrice=unit_price,
                    lineTotal=line_total,
                    customizations=item.get("customizations"),
                    isCustom=True,
                )
            )
    return lines, total


def pending_to_out(db: Session, action: PendingAction) -> PendingActionOut:
    payload = action.payload or {}
    lines, total = _proposal_preview(db, action)
    return PendingActionOut(
        id=action.id,
        agentName=action.agent_name,
        actionType=action.action_type,
        payload=payload,
        summary=action.summary,
        status=action.status,
        missingFields=action.missing_fields or [],
        idempotencyKey=action.idempotency_key,
        createdAt=action.created_at,
        resolvedAt=action.resolved_at,
        rejectionReason=action.rejection_reason,
        customerName=payload.get("customer_name"),
        customerPhone=payload.get("customer_phone"),
        deliveryType=payload.get("delivery_type"),
        deliveryDate=payload.get("delivery_date"),
        deliveryAddress=payload.get("delivery_address"),
        notes=payload.get("notes"),
        items=lines,
        total=total,
    )


@router.post("/assistant/chat", response_model=AssistantResponse)
def chat(
    payload: AssistantRequest,
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AssistantResponse:
    return orchestrator.handle(
        db,
        payload.message,
        conversation_id=payload.conversation_id,
        mode=payload.mode,
        actor_user_id=user.id,
    )


@router.post("/order-intake/parse", response_model=AssistantResponse)
def parse_order_intake(
    payload: AssistantRequest,
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AssistantResponse:
    return orchestrator.handle(
        db,
        payload.message,
        conversation_id=payload.conversation_id,
        mode="orders",
        actor_user_id=user.id,
    )


@router.get("/proposals", response_model=list[PendingActionOut])
def proposals(
    status: str = Query(default="pending"),
    db: Session = Depends(get_db),
) -> list[PendingActionOut]:
    stmt = select(PendingAction).order_by(PendingAction.created_at.desc())
    if status != "all":
        stmt = stmt.where(PendingAction.status == status)
    return [pending_to_out(db, a) for a in db.scalars(stmt).all()]


@router.get("/proposals/{proposal_id}", response_model=PendingActionOut)
def proposal_detail(proposal_id: int, db: Session = Depends(get_db)) -> PendingActionOut:
    action = db.get(PendingAction, proposal_id)
    if not action:
        raise HTTPException(status_code=404, detail="Proposal not found")
    return pending_to_out(db, action)


@router.patch("/proposals/{proposal_id}", response_model=PendingActionOut)
def edit_proposal(
    proposal_id: int,
    payload: ProposalEdit,
    db: Session = Depends(get_db),
) -> PendingActionOut:
    action = db.get(PendingAction, proposal_id)
    if not action:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if action.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending proposals can be edited")
    raw_payload = dict(payload.payload or {})
    raw_intake = raw_payload.get("raw_intake_text")
    try:
        request = PublicOrderRequest.model_validate(raw_payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    invalid_products = catalogue_item_errors(db, request.items)
    if invalid_products:
        raise HTTPException(
            status_code=422,
            detail=(
                "Unknown or unavailable catalogue product: "
                + ", ".join(sorted(set(invalid_products)))
            ),
        )

    normalised = request.model_dump(mode="json")
    normalised["raw_intake_text"] = raw_intake
    normalised["_price_snapshot"] = catalogue_price_snapshot(db, request.items)
    action.payload = normalised
    action.summary = payload.summary or summarize_draft(normalised, db)
    db.commit()
    db.refresh(action)
    return pending_to_out(db, action)


@router.post("/proposals/{proposal_id}/approve", response_model=OrderOut)
def approve_proposal(
    proposal_id: int,
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> OrderOut:
    action = db.get(PendingAction, proposal_id)
    if not action:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if action.status != "pending":
        raise HTTPException(status_code=409, detail="Proposal has already been resolved")
    if action.action_type != "create_order":
        raise HTTPException(status_code=400, detail="Unsupported proposal type")
    try:
        order = approve_pending_order(db, action, user.id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    mark_conversation_resolved(db, proposal_id, "approved")
    detail = get_order(db, order.id)
    if not detail:
        raise HTTPException(status_code=500, detail="Order was created but could not be loaded")
    return order_to_out(detail)


@router.post("/proposals/{proposal_id}/reject", response_model=PendingActionOut)
def reject_proposal(
    proposal_id: int,
    payload: RejectRequest,
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> PendingActionOut:
    action = db.get(PendingAction, proposal_id)
    if not action:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if action.status != "pending":
        raise HTTPException(status_code=409, detail="Proposal has already been resolved")
    action.status = "rejected"
    action.resolved_by = user.id
    action.resolved_at = utcnow()
    action.rejection_reason = payload.reason
    db.commit()
    db.refresh(action)
    mark_conversation_resolved(db, proposal_id, "rejected")
    return pending_to_out(db, action)


@router.get("/assistant/conversations/{conversation_id}", response_model=ConversationOut)
def conversation_detail(conversation_id: str, db: Session = Depends(get_db)) -> ConversationOut:
    conversation = get_conversation(db, conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    messages = [
        ChatMessage(
            role=m.get("role", "assistant"),
            content=m.get("content", ""),
            agent=m.get("agent"),
            model=m.get("model"),
            intent=m.get("intent"),
            toolCalls=m.get("toolCalls") or [],
        )
        for m in (conversation.messages or [])
        if isinstance(m, dict) and m.get("content")
    ]
    return ConversationOut(
        conversationId=conversation.conversation_id,
        status=conversation.status,
        draft=conversation.draft or {},
        missingFields=conversation.missing_fields or [],
        proposalId=conversation.proposal_id,
        messages=messages,
        updatedAt=conversation.updated_at or conversation.last_message_at,
    )


@router.get("/agent-runs")
def agent_runs(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)):
    runs = db.scalars(select(AgentRun).order_by(AgentRun.created_at.desc()).limit(limit)).all()
    return [
        {
            "id": run.id,
            "conversationId": run.conversation_id,
            "agent": run.agent_name,
            "model": run.model,
            "status": run.status,
            "latencyMs": run.latency_ms,
            "createdAt": run.created_at,
        }
        for run in runs
    ]


@router.post("/marketing/generate", response_model=MarketingPreviewOut)
def generate_marketing(
    payload: MarketingGenerateRequest,
    db: Session = Depends(get_db),
) -> MarketingPreviewOut:
    return generate_marketing_preview(
        db,
        product_ids=payload.productIds,
        platform=payload.platform,
        tone=payload.tone,
    )


@router.get("/marketing/drafts", response_model=list[MarketingDraftOut])
def marketing_drafts(db: Session = Depends(get_db)) -> list[MarketingDraftOut]:
    drafts = db.scalars(select(MarketingDraft).order_by(MarketingDraft.created_at.desc())).all()
    return [
        MarketingDraftOut(
            id=draft.id,
            platform=draft.platform,
            title=draft.title,
            body=draft.body,
            hashtags=draft.hashtags,
            status=draft.status,
            createdByAgent=draft.created_by_agent,
            createdAt=draft.created_at,
        )
        for draft in drafts
    ]


@router.post("/marketing/drafts", response_model=MarketingDraftOut, status_code=201)
def create_marketing_draft(
    payload: MarketingDraftCreate,
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> MarketingDraftOut:
    draft = MarketingDraft(
        platform=payload.platform,
        title=payload.title,
        body=payload.body,
        hashtags=payload.hashtags,
        product_ids=payload.product_ids,
        status="draft",
        created_by_agent=None,
        reviewed_by=user.id,
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return MarketingDraftOut(
        id=draft.id,
        platform=draft.platform,
        title=draft.title,
        body=draft.body,
        hashtags=draft.hashtags,
        status=draft.status,
        createdByAgent=draft.created_by_agent,
        createdAt=draft.created_at,
    )

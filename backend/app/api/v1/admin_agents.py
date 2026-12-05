from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.order_tools import approve_pending_order
from app.agents.orchestrator import orchestrator
from app.api.deps import get_current_admin
from app.db.session import get_db
from app.models import AdminUser, AgentRun, MarketingDraft, PendingAction, utcnow
from app.schemas import (
    AssistantRequest,
    AssistantResponse,
    ChatMessage,
    ConversationOut,
    MarketingDraftCreate,
    MarketingDraftOut,
    OrderOut,
    PendingActionOut,
    ProposalEdit,
    RejectRequest,
)
from app.services.conversations import get_conversation, mark_conversation_resolved
from app.services.orders import get_order, order_to_out


router = APIRouter(prefix="/admin", tags=["admin-agents"], dependencies=[Depends(get_current_admin)])


def pending_to_out(action: PendingAction) -> PendingActionOut:
    return PendingActionOut(
        id=action.id,
        agentName=action.agent_name,
        actionType=action.action_type,
        payload=action.payload or {},
        summary=action.summary,
        status=action.status,
        missingFields=action.missing_fields or [],
        idempotencyKey=action.idempotency_key,
        createdAt=action.created_at,
        resolvedAt=action.resolved_at,
        rejectionReason=action.rejection_reason,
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
    return [pending_to_out(a) for a in db.scalars(stmt).all()]


@router.get("/proposals/{proposal_id}", response_model=PendingActionOut)
def proposal_detail(proposal_id: int, db: Session = Depends(get_db)) -> PendingActionOut:
    action = db.get(PendingAction, proposal_id)
    if not action:
        raise HTTPException(status_code=404, detail="Proposal not found")
    return pending_to_out(action)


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
    action.payload = payload.payload
    if payload.summary:
        action.summary = payload.summary
    db.commit()
    db.refresh(action)
    return pending_to_out(action)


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
    return pending_to_out(action)


@router.get("/assistant/conversations/{conversation_id}", response_model=ConversationOut)
def conversation_detail(conversation_id: str, db: Session = Depends(get_db)) -> ConversationOut:
    conversation = get_conversation(db, conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    messages = [
        ChatMessage(role=m.get("role", "assistant"), content=m.get("content", ""))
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

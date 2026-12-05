from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin
from app.core.config import settings
from app.core.security import (
    hash_token,
    new_session_token,
    session_expiry,
    verify_password,
)
from app.db.session import get_db
from app.models import AdminSession, AdminUser, utcnow
from app.schemas import AdminOut, LoginRequest


router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=AdminOut)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)) -> AdminOut:
    email = payload.email.strip().lower()
    user = db.scalar(select(AdminUser).where(AdminUser.email == email))
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = new_session_token()
    session = AdminSession(
        user_id=user.id,
        token_hash=hash_token(token),
        expires_at=session_expiry(),
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent", "")[:512],
    )
    db.add(session)
    db.commit()

    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
        max_age=settings.session_days * 24 * 60 * 60,
        path="/",
    )
    return AdminOut(id=user.id, email=user.email, name=user.name)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> Response:
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        session = db.scalar(select(AdminSession).where(AdminSession.token_hash == hash_token(token)))
        if session:
            session.revoked_at = utcnow()
            db.commit()
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=AdminOut)
def me(user: AdminUser = Depends(get_current_admin)) -> AdminOut:
    return AdminOut(id=user.id, email=user.email, name=user.name)

"""Authentication endpoints using HMAC-SHA256 signed Bearer session tokens."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.auth.rbac import (
    ROLE_CAPABILITIES,
    AuthenticatedSession,
    create_session_token,
    get_current_session,
    revoke_session_token,
)
from backend.app.db.models import User
from backend.app.db.session import append_audit_event, get_db

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=180, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    role: str
    team: str
    capabilities: list[str] = []


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = 86400
    user: UserOut


def _serialize_user(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        name=user.name,
        email=user.email,
        role=user.role,
        team=user.team,
        capabilities=sorted(ROLE_CAPABILITIES.get(user.role, set())),
    )


@router.get("/demo-users", response_model=list[UserOut])
def list_demo_users(db: Session = Depends(get_db)) -> list[UserOut]:
    """List seeded organization accounts available for role login."""
    users = db.query(User).order_by(User.role, User.name).all()
    return [_serialize_user(u) for u in users]


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    """Authenticate by email and issue a signed HMAC-SHA256 Bearer session token."""
    user = db.query(User).filter(User.email == body.email.lower()).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials: account not found.",
        )

    token, payload = create_session_token(user, ttl_seconds=86400)
    append_audit_event(
        db,
        actor_type="user",
        actor_id=user.id,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
        after={"role": user.role, "jti": payload["jti"]},
        reason="Signed session token issued",
    )
    db.commit()

    return LoginResponse(access_token=token, user=_serialize_user(user))


@router.post("/logout")
def logout(
    session: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict:
    """Invalidate current Bearer session token."""
    revoke_session_token(session.jti)
    append_audit_event(
        db,
        actor_type="user",
        actor_id=session.user.id,
        action="auth.logout",
        entity_type="user",
        entity_id=session.user.id,
        after={"jti": session.jti},
        reason="Session token revoked by user logout",
    )
    db.commit()
    return {"status": "logged_out"}


@router.get("/me", response_model=UserOut)
def get_me(session: AuthenticatedSession = Depends(get_current_session)) -> UserOut:
    """Return currently authenticated user profile from signed Bearer token."""
    return _serialize_user(session.user)

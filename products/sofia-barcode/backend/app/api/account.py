from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.auth import user_out
from app.api.deps import current_session, web_user
from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import hash_password, new_token, token_hash, verify_password
from app.models import ApiKey, User, UserSession, now
from app.services import audit, plans

router = APIRouter(prefix="/users/me", tags=["Mi cuenta"])


class Profile(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)


class Password(BaseModel):
    current: str = Field(max_length=128)
    new: str = Field(min_length=10, max_length=128)


class KeyName(BaseModel):
    name: str = Field(min_length=2, max_length=60)


@router.get("")
def me(user: User = Depends(web_user)):
    return user_out(user)


@router.patch("")
def update_me(body: Profile, user: User = Depends(web_user), db: Session = Depends(get_db)):
    user.full_name = body.full_name.strip()
    db.commit()
    return user_out(user)


@router.post("/password")
def change_password(body: Password, session: UserSession = Depends(current_session),
                    user: User = Depends(web_user), db: Session = Depends(get_db)):
    if not verify_password(body.current, user.password_hash):
        raise AppError("La contraseña actual no es correcta.", 400, "credenciales")
    user.password_hash = hash_password(body.new)
    db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.id != session.id,
                                         UserSession.revoked_at.is_(None)).values(revoked_at=now()))
    audit.log(db, "cuenta.clave_cambiada", user.id)
    db.commit()
    return {"ok": True}


@router.get("/sessions")
def sessions(session: UserSession = Depends(current_session), db: Session = Depends(get_db)):
    rows = db.scalars(select(UserSession).where(
        UserSession.user_id == session.user_id, UserSession.revoked_at.is_(None), UserSession.expires_at > now())
        .order_by(UserSession.id.desc()))
    return [{"id": r.id, "ip": r.ip, "user_agent": r.user_agent, "created_at": r.created_at,
             "current": r.id == session.id} for r in rows]


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: int, user: User = Depends(web_user), db: Session = Depends(get_db)):
    row = db.get(UserSession, session_id)
    if not row or row.user_id != user.id:
        raise AppError("Sesión no encontrada.", 404, "no_encontrado")
    row.revoked_at = now()
    db.commit()
    return {"ok": True}


@router.get("/api-keys")
def keys(user: User = Depends(web_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(ApiKey).where(ApiKey.user_id == user.id, ApiKey.revoked_at.is_(None))
                      .order_by(ApiKey.id.desc()))
    return [{"id": r.id, "name": r.name, "prefix": r.prefix, "created_at": r.created_at} for r in rows]


@router.post("/api-keys", status_code=201)
def create_key(body: KeyName, user: User = Depends(web_user), db: Session = Depends(get_db)):
    plans.quota(db, user).require("api", "acceso por API")
    key = "sbk_" + new_token()
    row = ApiKey(user_id=user.id, name=body.name, prefix=key[:10], key_hash=token_hash(key))
    db.add(row)
    audit.log(db, "clave_api.creada", user.id)
    db.commit()
    return {"id": row.id, "key": key}  # se muestra una sola vez


@router.delete("/api-keys/{key_id}")
def revoke_key(key_id: int, user: User = Depends(web_user), db: Session = Depends(get_db)):
    row = db.get(ApiKey, key_id)
    if not row or row.user_id != user.id:
        raise AppError("Clave no encontrada.", 404, "no_encontrado")
    row.revoked_at = now()
    db.commit()
    return {"ok": True}

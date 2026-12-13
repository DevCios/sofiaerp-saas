from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import COOKIE, check_csrf, current_session, set_cookie, web_user
from app.core import mail, ratelimit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import hash_password, new_token, token_hash, verify_password
from app.models import EmailToken, Role, User, UserSession, now
from app.services import audit, turnstile

router = APIRouter(prefix="/auth", tags=["Autenticación"], dependencies=[Depends(check_csrf)])


class Register(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=2, max_length=120)
    captcha: str = Field("", max_length=2048)


class Login(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class Email(BaseModel):
    email: EmailStr


class Token(BaseModel):
    token: str = Field(max_length=200)


class Reset(Token):
    password: str = Field(min_length=10, max_length=128)


def user_out(user: User) -> dict:
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role.name,
            "email_verified": bool(user.email_verified_at),
            "verification_required": get_settings().verification_required}


def _email_link(db: Session, user: User, purpose: str, hours: int, background: BackgroundTasks) -> None:
    token = new_token()
    db.add(EmailToken(user_id=user.id, purpose=purpose, token_hash=token_hash(token),
                      expires_at=now() + timedelta(hours=hours)))
    path, subject = (("/verificar", "Verifica tu correo") if purpose == "verify"
                     else ("/restablecer", "Restablece tu contraseña"))
    link = f"{get_settings().public_url.rstrip('/')}{path}?token={token}"
    background.add_task(mail.send, user.email, f"SOFIA BARCODE: {subject}",
                        f"{subject} abriendo este enlace (vale {hours} horas):\n\n{link}\n\n"
                        "Si no lo pediste, ignora este mensaje.")


def _start_session(db: Session, user: User, request: Request, response: Response) -> None:
    token = new_token()
    db.add(UserSession(user_id=user.id, token_hash=token_hash(token),
                       expires_at=now() + timedelta(days=get_settings().session_days),
                       ip=ratelimit.client_ip(request), user_agent=request.headers.get("user-agent", "")[:200]))
    set_cookie(response, token)


def _consume(db: Session, token: str, purpose: str) -> User:
    row = db.scalar(select(EmailToken).where(
        EmailToken.token_hash == token_hash(token), EmailToken.purpose == purpose,
        EmailToken.used_at.is_(None), EmailToken.expires_at > now()).with_for_update())
    if not row:
        raise AppError("El enlace no es válido o ya venció.", 400, "enlace_invalido")
    row.used_at = now()
    return db.get(User, row.user_id)


@router.get("/config")
def public_config():
    settings = get_settings()
    return {"turnstile_site_key": settings.turnstile_site_key if settings.turnstile_enabled else None}


@router.post("/register", status_code=201)
def register(body: Register, request: Request, response: Response, background: BackgroundTasks,
             db: Session = Depends(get_db)):
    ratelimit.check(f"register:{ratelimit.client_ip(request)}", 5, 600)
    turnstile.verify(body.captcha, ratelimit.client_ip(request))
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise AppError("Ya existe una cuenta con ese correo.", 409, "correo_en_uso")
    role = db.scalar(select(Role).where(Role.name == "user"))
    user = User(email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password), role=role)
    db.add(user)
    db.flush()
    _email_link(db, user, "verify", 48, background)
    _start_session(db, user, request, response)
    audit.log(db, "cuenta.registro", user.id, ratelimit.client_ip(request))
    db.commit()
    return user_out(user)


@router.post("/login")
def login(body: Login, request: Request, response: Response, db: Session = Depends(get_db)):
    email = body.email.lower()
    ip = ratelimit.client_ip(request)
    ratelimit.check(f"login:{ip}", 20, 300)
    ratelimit.check(f"login:{email}", 8, 300)
    user = db.scalar(select(User).where(User.email == email))
    if not verify_password(body.password, user.password_hash if user else None) or not user.is_active:
        audit.log(db, "sesion.fallida", user.id if user else None, ip)
        db.commit()
        raise AppError("Correo o contraseña incorrectos.", 401, "credenciales")
    _start_session(db, user, request, response)
    audit.log(db, "sesion.inicio", user.id, ip)
    db.commit()
    return user_out(user)


@router.post("/logout")
def logout(response: Response, session: UserSession = Depends(current_session), db: Session = Depends(get_db)):
    session.revoked_at = now()
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.post("/verify")
def verify(body: Token, db: Session = Depends(get_db)):
    user = _consume(db, body.token, "verify")
    user.email_verified_at = user.email_verified_at or now()
    db.commit()
    return {"ok": True}


@router.post("/resend-verification")
def resend(background: BackgroundTasks, user: User = Depends(web_user), db: Session = Depends(get_db)):
    ratelimit.check(f"resend:{user.id}", 3, 600)
    if not user.email_verified_at:
        _email_link(db, user, "verify", 48, background)
        db.commit()
    return {"ok": True}


@router.post("/forgot")
def forgot(body: Email, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    ratelimit.check(f"forgot:{ratelimit.client_ip(request)}", 5, 600)
    user = db.scalar(select(User).where(User.email == body.email.lower(), User.is_active))
    if user:
        _email_link(db, user, "reset", 2, background)
        db.commit()
    # Misma respuesta exista o no la cuenta
    return {"ok": True}


@router.post("/reset")
def reset(body: Reset, db: Session = Depends(get_db)):
    user = _consume(db, body.token, "reset")
    user.password_hash = hash_password(body.password)
    user.email_verified_at = user.email_verified_at or now()
    db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
               .values(revoked_at=now()))
    audit.log(db, "cuenta.clave_restablecida", user.id)
    db.commit()
    return {"ok": True}

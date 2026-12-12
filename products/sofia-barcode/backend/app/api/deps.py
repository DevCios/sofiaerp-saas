"""Autenticación por cookie de sesión o clave API, y roles."""
from fastapi import Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import token_hash
from app.models import ApiKey, User, UserSession, now
from app.services import plans

COOKIE = "sb_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "sofia-barcode"


def check_csrf(request: Request) -> None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origin = request.headers.get("origin")
    if request.headers.get(CSRF_HEADER) != CSRF_VALUE or (origin and origin.rstrip("/") not in get_settings().origins):
        raise AppError("Solicitud rechazada por seguridad.", 403, "csrf")


def current_session(request: Request, db: Session = Depends(get_db)) -> UserSession:
    token = request.cookies.get(COOKIE)
    session = token and db.scalar(select(UserSession).where(
        UserSession.token_hash == token_hash(token), UserSession.revoked_at.is_(None),
        UserSession.expires_at > now()))
    if not session:
        raise AppError("Inicia sesión para continuar.", 401, "sin_sesion")
    check_csrf(request)
    return session


def web_user(session: UserSession = Depends(current_session), db: Session = Depends(get_db)) -> User:
    """Solo sesión de navegador: cuenta, facturación y administración."""
    user = db.get(User, session.user_id)
    if not user or not user.is_active:
        raise AppError("La cuenta está desactivada.", 401, "sin_sesion")
    return user


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Sesión o clave API: rutas de códigos, plantillas y consumo."""
    key = request.headers.get("x-api-key")
    if not key:
        return web_user(current_session(request, db), db)
    row = db.scalar(select(ApiKey).where(ApiKey.key_hash == token_hash(key), ApiKey.revoked_at.is_(None)))
    user = row and db.get(User, row.user_id)
    if not user or not user.is_active:
        raise AppError("Clave API no válida.", 401, "clave_invalida")
    plans.quota(db, user).require("api", "acceso por API")
    return user


def verified_user(user: User = Depends(current_user)) -> User:
    if get_settings().verification_required and not user.email_verified_at:
        raise AppError("Verifica tu correo para generar códigos.", 403, "correo_sin_verificar")
    return user


def admin_user(user: User = Depends(web_user)) -> User:
    if not user.is_admin:
        raise AppError("No tienes permiso para esta sección.", 403, "sin_permiso")
    return user


def set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(COOKIE, token, max_age=s.session_days * 86400, httponly=True,
                        secure=s.public_url.startswith("https"), samesite="lax", path="/")

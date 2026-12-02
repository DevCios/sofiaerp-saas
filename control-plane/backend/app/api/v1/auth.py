"""
Endpoints de Identidad, Autenticación Central, MFA y OIDC con PKCE.
"""
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, status, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, EmailStr
from app.core.database import get_db_session
from app.core.security import verify_password, create_access_token, decode_token
from app.core.config import settings
from app.core.login_guard import LoginGuard, client_ip

_login_guard = LoginGuard(settings.REDIS_URL, "cp")
from app.api.deps import get_current_user
from app.models.user import User, UserTenantMembership
from app.models.tenant import Tenant
from app.schemas.user import UserLogin, Token
from app.services.mfa_service import MFAService
from app.services.oidc_service import OIDCService

router = APIRouter(prefix="/auth", tags=["Identidad & Autenticación (OIDC & MFA)"])


# ------------------------------------------------------------------------------
# Esquemas Pydantic específicos para MFA y PKCE
# ------------------------------------------------------------------------------
class MFASetupResponse(BaseModel):
    secret: str
    provisioning_uri: str
    recovery_codes: List[str]


class MFAEnableRequest(BaseModel):
    user_id: str
    secret: str
    code: str
    recovery_code_hashes: List[str]


class AuthorizeRequest(BaseModel):
    client_id: str
    redirect_uri: str
    code_challenge: str
    code_challenge_method: str = "S256"
    state: Optional[str] = None
    nonce: Optional[str] = None
    tenant_slug: Optional[str] = None
    email: EmailStr
    password: str
    mfa_code: Optional[str] = None


class TokenExchangeRequest(BaseModel):
    grant_type: str = "authorization_code"
    client_id: str
    code: str
    redirect_uri: str
    code_verifier: str


# ------------------------------------------------------------------------------
# Endpoints de Login y JWKS
# ------------------------------------------------------------------------------
@router.post("/login", response_model=Token, summary="Inicio de sesión centralizado con soporte MFA")
async def login(credentials: UserLogin, request: Request, db: AsyncSession = Depends(get_db_session)):
    ip = client_ip(request)
    await _login_guard.check(credentials.email, ip)
    stmt = select(User).where(User.email == credentials.email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if not user or not verify_password(credentials.password, user.password_hash):
        await _login_guard.register_failure(credentials.email, ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales de acceso inválidas.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Usuario inactivo.")

    # Verificación de MFA si está activado
    if user.mfa_enabled:
        if not credentials.mfa_code:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="MFA_REQUIRED: Ingrese el código de su aplicación autenticadora.",
            )
        if not MFAService.verify_totp_code(user.mfa_secret, credentials.mfa_code):
            await _login_guard.register_failure(credentials.email, ip)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Código MFA inválido o expirado.",
            )

    tenant_id = None
    roles = []
    if credentials.tenant_slug:
        t_res = await db.execute(select(Tenant).where(Tenant.slug == credentials.tenant_slug))
        tenant = t_res.scalar_one_or_none()
        if not tenant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant no encontrado.")
        
        mem_res = await db.execute(
            select(UserTenantMembership).where(
                UserTenantMembership.user_id == user.id,
                UserTenantMembership.tenant_id == tenant.id,
                UserTenantMembership.is_enabled == True,
            )
        )
        membership = mem_res.scalar_one_or_none()
        if not membership and not user.is_superadmin:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acceso denegado en este tenant.")
        tenant_id = str(tenant.id)
        if membership:
            roles.append(membership.role)

    await _login_guard.register_success(credentials.email)
    token = create_access_token(
        subject=str(user.id),
        tenant_id=tenant_id,
        roles=roles,
        extra_claims={"email": user.email, "name": user.full_name},
    )

    return Token(
        access_token=token,
        token_type="bearer",
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        tenant_id=tenant_id,
        roles=roles,
    )


# ------------------------------------------------------------------------------
# Endpoints de Multi-Factor Authentication (MFA)
# ------------------------------------------------------------------------------
@router.post("/mfa/setup", response_model=MFASetupResponse, summary="Generar configuración de MFA")
async def mfa_setup(
    user_email: EmailStr,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    if current_user.email != user_email and not current_user.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No autorizado para configurar MFA de otro usuario.")

    stmt = select(User).where(User.email == user_email)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado.")

    secret = MFAService.generate_totp_secret()
    provisioning_uri = MFAService.get_provisioning_uri(secret, user.email)
    plain_codes, hashed_codes = MFAService.generate_recovery_codes()

    return MFASetupResponse(
        secret=secret,
        provisioning_uri=provisioning_uri,
        recovery_codes=plain_codes,
    )


@router.post("/mfa/enable", summary="Confirmar y activar MFA en la cuenta del usuario")
async def mfa_enable(
    payload: MFAEnableRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    if str(current_user.id) != str(payload.user_id) and not current_user.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No autorizado para activar MFA en otra cuenta.")

    # Validar que el código suministrado corresponda al secreto
    if not MFAService.verify_totp_code(payload.secret, payload.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El código suministrado no es válido. Verifique la hora de su dispositivo.",
        )

    stmt = select(User).where(User.id == payload.user_id)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado.")

    user.mfa_enabled = True
    user.mfa_secret = payload.secret
    await db.commit()

    return {"status": "SUCCESS", "message": "Autenticación Multifactor activada exitosamente."}


# ------------------------------------------------------------------------------
# Endpoints OIDC con PKCE
# ------------------------------------------------------------------------------
def _validate_oidc_redirect_uri(redirect_uri: str) -> None:
    """Impide open-redirect exigiendo HTTPS y host perteneciente al ecosistema SOFIA."""
    from urllib.parse import urlparse

    parsed = urlparse((redirect_uri or "").strip())
    host = (parsed.hostname or "").lower()
    if not host:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="redirect_uri inválida.")
    if parsed.scheme == "http" and host in ("localhost", "127.0.0.1") and settings.ENVIRONMENT != "production":
        return
    if parsed.scheme != "https":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="redirect_uri debe usar HTTPS.")
    allowed_roots = {
        settings.PLATFORM_DOMAIN.lower(),
        settings.TENANT_DOMAIN.lower(),
        "mercadowanka.com",
        "apisunat.pro",
    }
    if not any(host == root or host.endswith(f".{root}") for root in allowed_roots):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="redirect_uri fuera de los dominios autorizados.")


def _get_oidc_redis():
    import redis.asyncio as aioredis
    return aioredis.from_url(settings.REDIS_URL, decode_responses=True)


@router.post("/oauth/authorize", summary="Solicitar código de autorización OIDC con PKCE")
async def oauth_authorize(
    payload: AuthorizeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Valida las credenciales del usuario y emite un authorization code vinculado al code_challenge (S256).
    """
    _validate_oidc_redirect_uri(payload.redirect_uri)

    clean_email = str(payload.email).strip().lower()
    ip = client_ip(request)
    await _login_guard.check(clean_email, ip)

    stmt = select(User).where(User.email == clean_email)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()

    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        await _login_guard.register_failure(clean_email, ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credenciales inválidas.")

    if user.mfa_enabled:
        if not payload.mfa_code or not MFAService.verify_totp_code(user.mfa_secret, payload.mfa_code):
            await _login_guard.register_failure(clean_email, ip)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Código MFA requerido o incorrecto.")

    await _login_guard.register_success(clean_email)

    tenant_id = None
    roles: List[str] = ["SUPERADMIN"] if user.is_superadmin else []
    if payload.tenant_slug:
        t_res = await db.execute(select(Tenant).where(Tenant.slug == payload.tenant_slug))
        tenant = t_res.scalar_one_or_none()
        if not tenant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant no encontrado.")
        if not user.is_superadmin:
            m_res = await db.execute(
                select(UserTenantMembership).where(
                    UserTenantMembership.user_id == user.id,
                    UserTenantMembership.tenant_id == tenant.id,
                    UserTenantMembership.is_enabled.is_(True),
                )
            )
            membership = m_res.scalar_one_or_none()
            if not membership:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sin acceso al tenant solicitado.")
            roles = [membership.role] if getattr(membership, "role", None) else ["USER"]
        tenant_id = str(tenant.id)

    redis_client = _get_oidc_redis()
    try:
        oidc = OIDCService(redis_client=redis_client)
        auth_code = await oidc.create_authorization_code(
            client_id=payload.client_id,
            redirect_uri=payload.redirect_uri,
            user_id=str(user.id),
            tenant_id=tenant_id,
            roles=roles,
            code_challenge=payload.code_challenge,
            code_challenge_method=payload.code_challenge_method,
            state=payload.state,
            nonce=payload.nonce,
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Servicio de autorización OIDC temporalmente no disponible.",
        )
    finally:
        await redis_client.aclose()

    sep = "&" if "?" in payload.redirect_uri else "?"
    return {
        "code": auth_code,
        "state": payload.state,
        "redirect_uri": f"{payload.redirect_uri}{sep}code={auth_code}&state={payload.state or ''}",
    }


@router.post("/oauth/token", summary="Canjear código de autorización y code_verifier por Access Token")
async def oauth_token(payload: TokenExchangeRequest):
    """
    Valida el code_verifier contra el code_challenge previo y emite el token JWT asimétrico.
    """
    if payload.grant_type != "authorization_code":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Grant type no soportado.")

    redis_client = _get_oidc_redis()
    try:
        oidc = OIDCService(redis_client=redis_client)
        tokens = await oidc.exchange_code_for_token(
            auth_code=payload.code,
            code_verifier=payload.code_verifier,
            redirect_uri=payload.redirect_uri,
            client_id=payload.client_id,
        )
        return tokens
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Servicio de tokens OIDC temporalmente no disponible.",
        )
    finally:
        await redis_client.aclose()


@router.get("/.well-known/jwks.json", summary="Claves públicas JWKS (RFC 7517) para validación offline")
async def get_jwks():
    import json
    import jwt as pyjwt
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    try:
        with open(settings.JWT_PUBLIC_KEY_PATH, "rb") as f:
            pub_pem_bytes = f.read()
        pub_key_obj = load_pem_public_key(pub_pem_bytes)
        jwk_dict = json.loads(pyjwt.algorithms.RSAAlgorithm.to_jwk(pub_key_obj))
        jwk_dict.update(
            {
                "use": "sig",
                "alg": settings.JWT_ALGORITHM,
                "kid": "sofia-auth-key-1",
                "public_key": pub_pem_bytes.decode("utf-8"),
            }
        )
        return {"keys": [jwk_dict]}
    except (FileNotFoundError, IOError):
        return {
            "status": "development_mode",
            "message": "Claves asimétricas no configuradas en ruta local. Usando fallback de desarrollo.",
        }

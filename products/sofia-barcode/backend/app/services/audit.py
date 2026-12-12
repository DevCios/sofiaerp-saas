from sqlalchemy.orm import Session

from app.models import AuditLog


def log(db: Session, action: str, user_id: int | None = None, ip: str = "", **detail) -> None:
    db.add(AuditLog(user_id=user_id, action=action, ip=ip, detail=detail))

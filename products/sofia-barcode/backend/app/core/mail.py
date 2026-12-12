import logging
import smtplib
from email.message import EmailMessage

from app.core.config import get_settings

log = logging.getLogger("sofia_barcode.mail")


def send(to: str, subject: str, body: str) -> None:
    s = get_settings()
    if not s.smtp_host:
        # En desarrollo el enlace queda en el registro del backend
        if s.production:
            log.error("SMTP sin configurar: no se envió '%s'", subject)
        else:
            log.warning("CORREO (no enviado, sin SMTP) para %s | %s\n%s", to, subject, body)
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
            smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException):
        log.exception("No se pudo enviar el correo '%s'", subject)

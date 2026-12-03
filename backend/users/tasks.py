import logging

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


def send_password_reset_email(recipient_email: str, uid: str, token: str) -> None:
    base_url = getattr(settings, "FRONTEND_URL", "http://localhost:5173").rstrip("/")
    try:
        send_mail(
            subject="Восстановление пароля — 3DPrint",
            message=(
                f"Ссылка для сброса: {base_url}/reset-password/{uid}/{token}\n"
                f"uid: {uid}\n"
                f"token: {token}\n"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient_email],
            fail_silently=False,
        )
    except Exception:
        logger.exception("Не удалось отправить письмо сброса пароля на %s", recipient_email)

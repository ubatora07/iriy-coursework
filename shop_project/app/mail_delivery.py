"""Отправка кода регистрации через Gmail."""
import os
import smtplib
import ssl
from email.message import EmailMessage


SENDER_EMAIL = "ubatora07@gmail.com"


class RegistrationMailError(Exception):
    """Письмо не удалось передать почтовому серверу."""


def send_registration_code(email: str, code: str) -> None:
    password = os.getenv("IRII_GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not password:
        raise RegistrationMailError("Отправка писем пока не настроена.")

    message = EmailMessage()
    message["From"] = f"Ирий <{SENDER_EMAIL}>"
    message["To"] = email
    message["Subject"] = "Код регистрации в Ирий"
    message.set_content(
        f"Ваш код регистрации: {code}\n\n"
        "Введите его на странице регистрации. Код действует 10 минут.\n"
        "Если вы не регистрировались в Ирий, просто пропустите это письмо."
    )

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10,
                              context=ssl.create_default_context()) as smtp:
            smtp.login(SENDER_EMAIL, password)
            smtp.send_message(message)
    except (smtplib.SMTPException, OSError, UnicodeError) as exc:
        raise RegistrationMailError("Не удалось отправить письмо. Попробуйте позже.") from exc

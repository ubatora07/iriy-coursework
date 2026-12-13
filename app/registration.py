"""Заявка хранится отдельно от аккаунта до проверки кода из письма."""
from contextlib import contextmanager
import hmac
import secrets
import time

from fastapi import HTTPException
from sqlalchemy import delete, select

from . import auth, mail_delivery
from .config import COOKIE_PREFIX, JWT_SECRET
from .models import PendingRegistration, User

CODE_LIFETIME = 600
SEND_INTERVAL = 60
MAX_ATTEMPTS = 5
REGISTRATION_COOKIE = f"{COOKIE_PREFIX}_registration"
EXPIRED = "Регистрация истекла. Заполните форму заново."
COOLDOWN = "Новое письмо можно запросить через минуту."
LOCKED = "Попытки закончились. Запросите новый код."
CONFLICT = "Этот логин или адрес почты уже используется."
UNDELIVERED = "Не удалось отправить письмо. Попробуйте позже."


@contextmanager
def write_transaction(db):
    # SQLite проверяет и меняет заявку последовательно даже при двух одновременных запросах.
    with db.begin():
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        yield


def code_digest(identifier, code):
    message = f"registration:{identifier}:{code}".encode()
    return hmac.digest(JWT_SECRET.encode(), message, "sha256").hex()


def new_code(pending, now):
    code = f"{secrets.randbelow(1_000_000):06d}"
    while code_digest(pending.id, code) == pending.code_digest:
        code = f"{secrets.randbelow(1_000_000):06d}"
    pending.code_digest = code_digest(pending.id, code)
    pending.sent_at = now
    pending.expires_at = now + CODE_LIFETIME
    pending.attempts = 0
    return code


def current(db, identifier):
    pending = db.get(PendingRegistration, identifier) if identifier and len(identifier) <= 64 else None
    if not pending or pending.expires_at <= time.time():
        raise HTTPException(410, EXPIRED)
    return pending


def check_available(db, username, email):
    existing = select(User.id).where((User.username == username) | (User.email == email))
    if db.scalar(existing) is not None:
        raise HTTPException(409, CONFLICT)


def start(db, data):
    password_hash = auth.hash_password(data.password)
    now = int(time.time())
    with write_transaction(db):
        db.execute(delete(PendingRegistration).where(PendingRegistration.expires_at <= now))
        check_available(db, data.username, data.email)
        previous = db.scalar(select(PendingRegistration).where(PendingRegistration.email == data.email))
        if previous:
            if previous.sent_at + SEND_INTERVAL > now:
                raise HTTPException(429, COOLDOWN)
            db.delete(previous)
            db.flush()
        identifier = secrets.token_urlsafe(32)
        pending = PendingRegistration(id=identifier, email=data.email, username=data.username,
                                      display_name=data.display_name or data.username, password_hash=password_hash)
        code = new_code(pending, now)
        db.add(pending)
    return deliver(db, identifier, data.email, code)


def resend(db, identifier):
    now = int(time.time())
    with write_transaction(db):
        pending = current(db, identifier)
        if pending.sent_at + SEND_INTERVAL > now:
            raise HTTPException(429, COOLDOWN)
        previous = (pending.code_digest, pending.sent_at, pending.expires_at, pending.attempts)
        email = pending.email
        code = new_code(pending, now)
    return deliver(db, identifier, email, code, previous)


def deliver(db, identifier, email, code, previous=None):
    # Не держим блокировку SQLite, пока почтовый сервер принимает письмо.
    try:
        mail_delivery.send_registration_code(email, code)
    except mail_delivery.RegistrationMailError:
        with write_transaction(db):
            saved = db.get(PendingRegistration, identifier, populate_existing=True)
            if saved and hmac.compare_digest(saved.code_digest, code_digest(saved.id, code)):
                if previous:
                    saved.code_digest, saved.sent_at, saved.expires_at, saved.attempts = previous
                else:
                    db.delete(saved)
        raise HTTPException(503, UNDELIVERED) from None
    return {"registration_id": identifier, "email": email}


def verify(db, identifier, code):
    with write_transaction(db):
        pending = current(db, identifier)
        if pending.attempts >= MAX_ATTEMPTS:
            raise HTTPException(429, LOCKED)
        if hmac.compare_digest(pending.code_digest, code_digest(identifier, code)):
            check_available(db, pending.username, pending.email)
            user = User(username=pending.username, email=pending.email, display_name=pending.display_name,
                        password_hash=pending.password_hash, role="buyer")
            db.add(user)
            db.delete(pending)
            return user
        pending.attempts += 1
        exhausted = pending.attempts >= MAX_ATTEMPTS
    # Сохраняем неудачную попытку в БД и только потом возвращаем ошибку.
    if exhausted:
        raise HTTPException(429, LOCKED)
    raise HTTPException(422, "Неверный код. Проверьте письмо и попробуйте ещё раз.")

"""Общая проверка JWT; API принимает Bearer, HTML-страницы — HttpOnly cookie."""
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit, urlunsplit

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import ACCESS_COOKIE, ACCESS_MINUTES, COOKIE_SECURE, CSRF_COOKIE, JWT_SECRET
from .database import get_db
from .models import User
from .schemas import ReturnPath

password_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__truncate_error=True)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token")
login_attempts = {}


def hash_password(password):
    return password_context.hash(password)


def authenticate(db, username, password):
    user = db.scalar(select(User).where(User.username == username.strip().lower()))
    try:
        valid = bool(user and password_context.verify(password, user.password_hash))
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise HTTPException(401, "Неверный логин или пароль", headers={"WWW-Authenticate": "Bearer"})
    return user


def limit_login(request):
    now = time.monotonic()
    for key, record in list(login_attempts.items()):
        if now - record[0] >= 60:
            del login_attempts[key]
    key = request.client.host if request.client else "local"
    start, count = login_attempts.get(key, (now, 0))
    if count >= 30 or (key not in login_attempts and len(login_attempts) >= 2000):
        raise HTTPException(429, "Слишком много попыток. Подождите минуту.")
    login_attempts[key] = (start, count + 1)


def access_token(user):
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user.id), "ver": user.token_version, "kind": "access", "iat": now,
                       "exp": now + timedelta(minutes=ACCESS_MINUTES)}, JWT_SECRET, algorithm="HS256")


def decode_token(token, kind):
    try:
        data = jwt.decode(token, JWT_SECRET, algorithms=["HS256"], options={"require": ["exp", "iat", "kind"]})
        if data.get("kind") != kind:
            raise ValueError("Wrong token purpose")
        return data
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(401, "Войдите в аккаунт заново", headers={"WWW-Authenticate": "Bearer"})


def user_from_token(db, token):
    data = decode_token(token, "access")
    try:
        user = db.get(User, int(data["sub"]))
    except (ValueError, TypeError, KeyError):
        user = None
    if not user or data.get("ver") != user.token_version:
        raise HTTPException(401, "Войдите в аккаунт заново", headers={"WWW-Authenticate": "Bearer"})
    return user


def api_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    return user_from_token(db, token)


def require_admin(user: User = Depends(api_user)):
    if user.role != "admin":
        raise HTTPException(403, "Доступно только администратору")
    return user


def canonical_page_path(value):
    """Старые закладки продолжают работать, но новая навигация использует ясные URL."""
    parsed = urlsplit(value)
    path = parsed.path
    if path in ("/study", "/study/"):
        path = "/catalog"
    elif path.startswith("/study/"):
        path = path[len("/study"):]
    return urlunsplit(("", "", path, parsed.query, parsed.fragment))


def safe_next(value=None):
    validated = ReturnPath() if value is None else ReturnPath(next=value)
    return canonical_page_path(validated.next)


def page_user(request, db, required=False, admin=False):
    token = request.cookies.get(ACCESS_COOKIE)
    user = None
    if token:
        try:
            user = user_from_token(db, token)
        except HTTPException:
            pass
    if not user and required:
        destination = canonical_page_path(request.url.path)
        if request.method not in ("GET", "HEAD"):
            destination = "/checkout" if destination == "/orders" else ("/cart" if "/cart" in destination else "/account")
        raise HTTPException(303, headers={"Location": "/login?" + urlencode({"next": destination})})
    if admin and (not user or user.role != "admin"):
        raise HTTPException(403, "Доступно только администратору")
    return user


def set_login_cookie(response, user):
    response.set_cookie(ACCESS_COOKIE, access_token(user), httponly=True, samesite="lax", secure=COOKIE_SECURE,
                        max_age=ACCESS_MINUTES * 60, path="/")


def logout(db, user):
    # Версия в БД аннулирует все ранее выданные токены без отдельного хранилища сессий.
    user.token_version += 1
    db.commit()


def csrf_for_page(request):
    token = request.cookies.get(CSRF_COOKIE)
    if token:
        try:
            decode_token(token, "csrf")
            return token
        except HTTPException:
            pass
    now = datetime.now(timezone.utc)
    return jwt.encode({"kind": "csrf", "nonce": secrets.token_urlsafe(24), "iat": now,
                       "exp": now + timedelta(hours=2)}, JWT_SECRET, algorithm="HS256")


def set_csrf_cookie(response, token):
    response.set_cookie(CSRF_COOKIE, token, httponly=True, samesite="lax", secure=COOKIE_SECURE, max_age=7200, path="/")


def validate_csrf(request, token):
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not token or not cookie or not hmac.compare_digest(str(token).encode("utf-8"), cookie.encode("utf-8")):
        raise HTTPException(403, "Форма устарела. Обновите страницу и повторите действие.")
    try:
        decode_token(cookie, "csrf")
    except HTTPException:
        raise HTTPException(403, "Форма устарела. Обновите страницу.")
    origin = request.headers.get("origin")
    expected = f"{request.url.scheme}://{request.url.netloc}"
    if origin and origin != expected:
        raise HTTPException(403, "Недопустимый источник запроса")

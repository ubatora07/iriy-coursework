"""Регистрация, вход и личный кабинет."""
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import auth, registration, schemas
from ..config import ACCESS_COOKIE, COOKIE_SECURE
from ..database import get_db
from ._common import Buyer, DB, errors, form_data, page, redirect, validate

api_router = APIRouter(prefix="/api")
study_router = APIRouter(prefix="/study", include_in_schema=False)


@api_router.post("/auth/register", response_model=schemas.RegistrationPending, status_code=202,
             tags=["Авторизация"], responses=errors(409, 429, 503))
def register(data: schemas.RegistrationInput, request: Request, db: DB):
    auth.limit_login(request)
    return registration.start(db, data)


@api_router.post("/auth/register/verify", response_model=schemas.UserRead, status_code=201,
             tags=["Авторизация"], responses=errors(409, 410, 429))
def verify_registration(data: schemas.RegistrationCode, request: Request, db: DB):
    auth.limit_login(request)
    return registration.verify(db, data.registration_id, data.code)


@api_router.post("/auth/register/resend", response_model=schemas.RegistrationPending, status_code=202,
             tags=["Авторизация"], responses=errors(410, 429, 503))
def resend_registration(data: schemas.RegistrationId, request: Request, db: DB):
    auth.limit_login(request)
    return registration.resend(db, data.registration_id)


@api_router.post("/auth/token", response_model=schemas.TokenRead, tags=["Авторизация"], responses=errors(401, 429))
def token(request: Request, db: DB, form: Annotated[OAuth2PasswordRequestForm, Depends()]):
    auth.limit_login(request)
    try:
        data = schemas.LoginInput(username=form.username, password=form.password)
    except ValidationError as error:
        raise RequestValidationError(error.errors()) from error
    user = auth.authenticate(db, data.username, data.password)
    return {"access_token": auth.access_token(user), "token_type": "bearer"}


@api_router.get("/users/me", response_model=schemas.UserRead, tags=["Авторизация"], responses=errors(401))
@api_router.get("/auth/me", response_model=schemas.UserRead, tags=["Авторизация"], include_in_schema=False)
def me(user: Buyer):
    return user


@api_router.post("/auth/logout", status_code=204, tags=["Авторизация"], responses=errors(401))
def logout(db: DB, user: Buyer):
    auth.logout(db, user)
    return Response(status_code=204)


def return_path(value=None):
    try:
        return auth.safe_next(value)
    except ValidationError as error:
        raise HTTPException(422, schemas.validation_message(error)) from error


@study_router.get("/login")
def login_page(request: Request, db: Session = Depends(get_db)):
    return page(request, db, "auth.html", {"register": False, "next_path": return_path(request.query_params.get("next"))})


@study_router.get("/register")
def register_page(request: Request, db: Session = Depends(get_db)):
    return page(request, db, "auth.html", {"register": True, "next_path": return_path(request.query_params.get("next"))})


@study_router.post("/login")
async def login(request: Request, db: Session = Depends(get_db)):
    destination = "/account"
    username = ""
    try:
        form = await form_data(request)
        username = str(form.get("username", ""))[:80]
        destination = return_path(form.pop("next", None))
        data = validate(schemas.LoginInput, form)
        auth.limit_login(request)
        user = auth.authenticate(db, data.username, data.password)
    except HTTPException as error:
        return page(request, db, "auth.html", {"register": False, "next_path": destination,
                    "username_value": username, "error": error.detail}, error.status_code)
    response = redirect(destination)
    auth.set_login_cookie(response, user)
    return response


@study_router.post("/register", name="register")
async def register_form(request: Request, db: Session = Depends(get_db)):
    destination = "/account"
    username = ""
    display_name = ""
    email = ""
    try:
        form = await form_data(request)
        username = str(form.get("username", ""))[:80]
        display_name = str(form.get("display_name", ""))[:80]
        email = str(form.get("email", ""))[:254]
        destination = return_path(form.pop("next", None))
        data = validate(schemas.RegistrationInput, form)
        auth.limit_login(request)
        pending = await run_in_threadpool(registration.start, db, data)
    except HTTPException as error:
        return page(request, db, "auth.html", {"register": True, "next_path": destination,
                    "username_value": username, "display_name_value": display_name, "email_value": email,
                    "error": error.detail}, error.status_code)
    response = redirect("/register/verify?" + urlencode({"next": destination}))
    set_registration_cookie(response, pending["registration_id"])
    return response


def set_registration_cookie(response, identifier):
    response.set_cookie(registration.REGISTRATION_COOKIE, identifier, max_age=registration.CODE_LIFETIME,
                        httponly=True, samesite="lax", secure=COOKIE_SECURE, path="/")


def verification_page(request, db, destination, error=None, notice=None):
    identifier = request.cookies.get(registration.REGISTRATION_COOKIE)
    try:
        pending = registration.current(db, identifier)
    except HTTPException as expired:
        problem = error or expired
        response = page(request, db, "auth.html", {"register": True, "next_path": destination, "error": problem.detail},
                        problem.status_code)
        response.delete_cookie(registration.REGISTRATION_COOKIE, path="/")
        return response
    return page(request, db, "verify_email.html", {"email": pending.email, "next_path": destination,
                "error": error.detail if error else None, "notice": notice}, error.status_code if error else 200)


@study_router.get("/register/verify")
def verify_page(request: Request, db: Session = Depends(get_db)):
    destination = return_path(request.query_params.get("next"))
    if not request.cookies.get(registration.REGISTRATION_COOKIE):
        return redirect("/register?" + urlencode({"next": destination}))
    return verification_page(request, db, destination)


@study_router.post("/register/verify", name="verify_registration")
async def verify_registration_form(request: Request, db: Session = Depends(get_db)):
    destination = "/account"
    try:
        form = await form_data(request)
        destination = return_path(form.pop("next", None))
        identifier = request.cookies.get(registration.REGISTRATION_COOKIE)
        if not identifier:
            raise HTTPException(410, registration.EXPIRED)
        data = validate(schemas.RegistrationCode, {**form, "registration_id": identifier})
        auth.limit_login(request)
        user = await run_in_threadpool(registration.verify, db, identifier, data.code)
    except HTTPException as error:
        return verification_page(request, db, destination, error=error)
    response = redirect(destination)
    response.delete_cookie(registration.REGISTRATION_COOKIE, path="/")
    auth.set_login_cookie(response, user)
    return response


@study_router.post("/register/resend", name="resend_registration")
async def resend_registration_form(request: Request, db: Session = Depends(get_db)):
    destination = "/account"
    identifier = request.cookies.get(registration.REGISTRATION_COOKIE)
    try:
        form = await form_data(request)
        destination = return_path(form.get("next"))
        auth.limit_login(request)
        await run_in_threadpool(registration.resend, db, identifier)
    except HTTPException as error:
        return verification_page(request, db, destination, error=error)
    response = verification_page(request, db, destination, notice="Новый код отправлен.")
    set_registration_cookie(response, identifier)
    return response


@study_router.post("/logout", name="logout")
async def logout_form(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    await form_data(request)
    auth.logout(db, user)
    response = redirect("/")
    response.delete_cookie(ACCESS_COOKIE, path="/")
    return response


@study_router.get("/account")
def account(request: Request, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True)
    return page(request, db, "account.html")

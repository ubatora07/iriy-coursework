"""Локальная демонстрация с двумя аккаунтами и новой базой на каждый запуск."""
import argparse
import os
import secrets
import socket
import tempfile
import webbrowser
from pathlib import Path

import uvicorn

ACCOUNTS = (
    {"username": "user", "password": "user1234", "role": "buyer", "display_name": "Покупатель"},
    {"username": "admin", "password": "admin1234", "role": "admin", "display_name": "Администратор"},
)


def local_socket():
    try:
        return socket.create_server(("127.0.0.1", 4181))
    except OSError:
        return socket.create_server(("127.0.0.1", 0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open", action="store_true", help="Открыть страницу входа в браузере")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="iriy-demo-") as folder, local_socket() as listener:
        # Настройки читаются при импорте приложения. Не используем личную БД и ключи из .env.
        path = Path(folder) / "demo.sqlite3"
        port = listener.getsockname()[1]
        os.environ.update(
            IRII_DATABASE_URL=f"sqlite:///{path.as_posix()}",
            JWT_SECRET_KEY=secrets.token_urlsafe(48),
            IRII_COOKIE_PREFIX=f"iriy_demo_{port}", IRII_COOKIE_SECURE="false",
            IRII_GMAIL_APP_PASSWORD="", OPENROUTER_API_KEY="", IRII_REFRESH_OSM="0",
        )
        from .auth import hash_password
        from .database import SessionLocal, engine
        from .main import app
        from .models import User
        from .setup import initialize_database

        if engine.url.database != path.as_posix() or path.exists():
            raise RuntimeError("Для демонстрации нужна новая временная база.")
        try:
            initialize_database()
            with SessionLocal.begin() as db:
                for account in ACCOUNTS:
                    db.add(User(username=account["username"], display_name=account["display_name"],
                                role=account["role"], password_hash=hash_password(account["password"])))
            app.state.demo_accounts = ACCOUNTS
            url = f"http://127.0.0.1:{port}/login"
            print(f"Демо Ирий — {url}  (Ctrl+C для остановки)", flush=True)
            if args.open:
                webbrowser.open(url)
            # База уже подготовлена выше. Повторно вызывать initialize_database при старте не нужно.
            server = uvicorn.Server(uvicorn.Config(app, lifespan="off", proxy_headers=False))
            server.run(sockets=[listener])
        finally:
            engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

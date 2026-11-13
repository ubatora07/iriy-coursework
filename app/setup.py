"""python -m app.setup init/admin/reset-study. Нет готового пароля администратора."""
import argparse
import getpass
import json
import shutil
from copy import deepcopy

from sqlalchemy import delete, func, select

from .config import BASE_DIR, DATA_DIR
from .database import Base, SessionLocal, engine
from .models import CartItem, Medicine, Order, OrderItem, Pharmacy, TrainingCategory, TrainingProduct, User

IMPORT_DIR = DATA_DIR / "imports"
CATEGORY_NAMES = {"cold": "Простуда", "pain": "От боли", "vitamins": "Витамины",
                  "allergy": "Аллергия", "care": "Уход и здоровье", "other": "Другие товары"}


def read_import(name):
    return json.loads((IMPORT_DIR / name).read_text(encoding="utf-8-sig"))


def prepare_imports():
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    locations = {"catalog.json": "public/data/catalog.json", "catalog-sources.json": "public/data/catalog-sources.json",
                 "pharmacies-cache.json": "server/data/pharmacies-cache.json",
                 "kokshetau-user-pharmacies.json": "server/data/kokshetau-user-pharmacies.json"}
    for name, relative in locations.items():
        destination = IMPORT_DIR / name
        if destination.exists():
            continue
        # Перенос готового комплекта использует data/imports. Совместимость нужна лишь при первом переходе.
        source = BASE_DIR / relative
        if not source.exists():
            raise RuntimeError(f"Нет файла импорта data/imports/{name}")
        shutil.copyfile(source, destination)


def seed_reference(db):
    if not db.scalar(select(func.count()).select_from(Medicine)):
        records = read_import("catalog.json")
        db.add_all([Medicine(id=item["id"], name=item["name"], category=item.get("category", "other"), position=index, data=item)
                    for index, item in enumerate(records)])
    if not db.scalar(select(func.count()).select_from(Pharmacy)):
        snapshot = read_import("pharmacies-cache.json")
        supplied = read_import("kokshetau-user-pharmacies.json")
        for city, data in snapshot["cities"].items():
            records = supplied["items"] if city == "Кокшетау" else data["items"]
            for item in records:
                db.add(Pharmacy(city=city, source_id=str(item["id"]), data=item))
    db.flush()


def seed_training(db):
    for slug, name in CATEGORY_NAMES.items():
        db.add(TrainingCategory(id=slug, name=name))
    db.flush()
    for category_index, slug in enumerate(CATEGORY_NAMES):
        source_items = db.scalars(select(Medicine).where(Medicine.category == slug).order_by(Medicine.position).limit(4))
        for index, source in enumerate(source_items, start=1):
            data = deepcopy(source.data)
            db.add(TrainingProduct(id=f"training-{slug}-{index}", category_id=slug, name=source.name,
                                   description=data.get("description") or data.get("subtitle") or "Учебная копия карточки справочника.",
                                   price_tiyn=30000 + category_index * 25000 + index * 17500,
                                   source_medicine_id=source.id, snapshot=data))


def initialize_database():
    prepare_imports()
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        # Состояние seed находится в самом файле SQLite, поэтому удалённые администратором
        # учебные товары не появляются заново после перезапуска.
        first_start = db.connection().exec_driver_sql("PRAGMA user_version").scalar() == 0
        seed_reference(db)
        if first_start:
            if not db.scalar(select(func.count()).select_from(TrainingCategory)):
                seed_training(db)
            db.connection().exec_driver_sql("PRAGMA user_version=1")
        db.commit()


def main():
    parser = argparse.ArgumentParser(description="Подготовка локального Ирий")
    parser.add_argument("command", choices=["init", "admin", "reset-study"])
    args = parser.parse_args()
    initialize_database()
    if args.command == "init":
        print("База готова. Реальный справочник и учебные данные разделены.")
    elif args.command == "admin":
        from .auth import hash_password
        from .schemas import UserCreate
        username = input("Логин администратора: ").strip()
        password = getpass.getpass("Новый пароль (не выводится): ")
        if password != getpass.getpass("Повторите пароль: "):
            raise SystemExit("Пароли не совпадают")
        data = UserCreate(username=username, password=password)
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.username == data.username))
            if user:
                user.password_hash = hash_password(data.password)
                user.role = "admin"
                user.token_version += 1
            else:
                db.add(User(username=data.username, password_hash=hash_password(data.password), role="admin"))
            db.commit()
        print("Администратор сохранён. Пароль хранится только в виде хеша.")
    else:
        if input("Удалить только учебные товары, корзины и заказы? Введите СБРОС: ") != "СБРОС":
            raise SystemExit("Сброс отменён")
        with SessionLocal() as db:
            for model in (OrderItem, Order, CartItem, TrainingProduct, TrainingCategory):
                db.execute(delete(model))
            seed_training(db)
            db.commit()
        print("Учебные данные восстановлены. Пользователи и справочник сохранены.")


if __name__ == "__main__":
    main()

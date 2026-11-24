"""python -m app.setup init/admin/reset-study. Нет готового пароля администратора."""
import argparse
import getpass
import json
from copy import deepcopy

from sqlalchemy import delete, func, inspect, select

from .config import DATA_DIR
from .database import Base, SessionLocal, engine
from .models import CartItem, Medicine, Order, OrderItem, Pharmacy, TrainingCategory, TrainingProduct, User
from .models.product import CATALOG_PRODUCT_PREFIX
from .product_descriptions import descriptions, reviewed_product

IMPORT_DIR = DATA_DIR / "imports"
CATEGORY_NAMES = {"cold": "Простуда", "pain": "От боли", "vitamins": "Витамины",
                  "allergy": "Аллергия", "care": "Уход и здоровье", "other": "Другие товары"}
LEGACY_PRODUCTS_PER_CATEGORY = 4


def read_import(name):
    return json.loads((IMPORT_DIR / name).read_text(encoding="utf-8-sig"))


def prepare_imports():
    """Исходные снимки передаются с проектом и никогда не берутся из соседнего checkout."""
    for name in ("catalog.json", "catalog-sources.json", "pharmacies-cache.json", "kokshetau-user-pharmacies.json",
                 "training-descriptions.json"):
        if not (IMPORT_DIR / name).is_file():
            raise RuntimeError(f"Нет файла импорта data/imports/{name}. Восстановите его из исходного комплекта.")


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
    seed_training_products(db)


def seed_training_products(db, *, expand_existing=False):
    categories = set(db.scalars(select(TrainingCategory.id)))
    linked = set(db.scalars(select(TrainingProduct.source_medicine_id)))
    for category_index, slug in enumerate(CATEGORY_NAMES):
        if slug not in categories:
            continue
        source_items = db.scalars(select(Medicine).where(Medicine.category == slug).order_by(Medicine.position))
        for index, source in enumerate(source_items, start=1):
            legacy = index <= LEGACY_PRODUCTS_PER_CATEGORY
            if source.id in linked or (expand_existing and legacy):
                continue
            identifier = f"training-{slug}-{index}" if legacy else CATALOG_PRODUCT_PREFIX + source.id
            price_slot = (index - 1) % LEGACY_PRODUCTS_PER_CATEGORY + 1
            data = deepcopy(source.data)
            review = reviewed_product(data)
            db.add(TrainingProduct(id=identifier, category_id=slug, name=source.name,
                                   description=review["description"] if review else data.get("description") or "",
                                   price_tiyn=30000 + category_index * 25000 + price_slot * 17500,
                                   source_medicine_id=source.id, snapshot=data))


def upgrade_product_descriptions(db):
    # Обновляем только старую автоматически скопированную фасовку исходного товара.
    products = db.scalars(select(TrainingProduct).where(TrainingProduct.source_medicine_id.in_(descriptions())))
    for product in products:
        snapshot = product.snapshot
        review = reviewed_product(snapshot)
        if (review and product.name == snapshot.get("name") and not snapshot.get("description")
                and product.description == snapshot.get("subtitle")):
            product.description = review["description"]


def initialize_database():
    prepare_imports()
    with SessionLocal(bind=engine) as db:
        # Состояние seed находится в самом файле SQLite, поэтому удалённые администратором
        # учебные товары не появляются заново после перезапуска.
        connection = db.connection()
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        Base.metadata.create_all(connection)
        version = connection.exec_driver_sql("PRAGMA user_version").scalar_one()
        seed_reference(db)
        if version == 0 and not db.scalar(select(func.count()).select_from(TrainingCategory)):
            seed_training(db)
        elif version < 5:
            # Старые четыре позиции категории могли быть удалены администратором.
            seed_training_products(db, expand_existing=True)
        if version < 2:
            upgrade_product_descriptions(db)
        if version < 3:
            if "display_name" not in {column["name"] for column in inspect(connection).get_columns("users")}:
                connection.exec_driver_sql("ALTER TABLE users ADD COLUMN display_name VARCHAR(80) NOT NULL DEFAULT ''")
                connection.exec_driver_sql("UPDATE users SET display_name = username")
        if version < 4:
            if "email" not in {column["name"] for column in inspect(connection).get_columns("users")}:
                connection.exec_driver_sql("ALTER TABLE users ADD COLUMN email VARCHAR(254)")
            connection.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)")
        if version < 5:
            connection.exec_driver_sql("PRAGMA user_version=5")
        db.commit()


def main():
    parser = argparse.ArgumentParser(description="Подготовка локального Ирий")
    parser.add_argument("command", choices=["init", "admin", "reset-study"])
    args = parser.parse_args()
    initialize_database()
    if args.command == "init":
        print("База готова. Реальный справочник и учебные данные разделены.")
    elif args.command == "admin":
        from pydantic import ValidationError
        from .auth import hash_password
        from .schemas import UserCreate
        username = input("Логин администратора: ").strip()
        password = getpass.getpass("Новый пароль (не выводится): ")
        if password != getpass.getpass("Повторите пароль: "):
            raise SystemExit("Пароли не совпадают")
        try:
            data = UserCreate(username=username, password=password)
        except ValidationError as error:
            # Полный repr ошибки Pydantic содержит введённые значения, в том числе пароль.
            messages = [str(item["loc"][0]) + ": " + item["msg"] for item in error.errors()]
            raise SystemExit("; ".join(messages)) from None
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.username == data.username))
            if user:
                user.password_hash = hash_password(data.password)
                user.role = "admin"
                user.token_version += 1
            else:
                db.add(User(username=data.username, display_name=data.username,
                            password_hash=hash_password(data.password), role="admin"))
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

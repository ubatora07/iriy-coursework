"""Одинаковые операции для JSON API и HTML-форм учебного магазина."""
from hashlib import sha256
import json
from math import ceil
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from . import auth
from .models import CartItem, Order, OrderItem, TrainingCategory, TrainingProduct
from .models.product import CATALOG_PRODUCT_PREFIX


def site_context(request, db):
    """Общая навигация и связь справочной карточки с существующим товаром для заказа."""
    user = auth.page_user(request, db)
    cart_count = 0
    order_count = 0
    if user:
        cart_count = db.scalar(select(func.coalesce(func.sum(CartItem.quantity), 0)).where(CartItem.user_id == user.id))
        order_count = db.scalar(select(func.count()).select_from(Order).where(Order.user_id == user.id))
    # Расширенный ассортимент доступен в магазине. В справочнике сохраняем прежние ссылки.
    reference_products = select(
        TrainingProduct.id, TrainingProduct.source_medicine_id, TrainingProduct.name, TrainingProduct.price_tiyn,
    ).where(
        TrainingProduct.source_medicine_id.is_not(None),
        ~TrainingProduct.id.startswith(CATALOG_PRODUCT_PREFIX),
    ).order_by(TrainingProduct.id)
    mapped = {}
    for product in db.execute(reference_products):
        mapped.setdefault(product.source_medicine_id, {
            "id": product.id, "name": product.name, "price_tiyn": product.price_tiyn,
        })
    return {"user": user, "csrf": auth.csrf_for_page(request), "cart_count": cart_count,
            "order_count": order_count, "shop_products": mapped}


def commit(db):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Такая запись уже существует или используется другими данными")


def categories(db):
    return list(db.scalars(select(TrainingCategory).order_by(TrainingCategory.name)))


def category(db, identifier):
    row = db.get(TrainingCategory, identifier)
    if not row:
        raise HTTPException(404, "Категория не найдена")
    return row


def create_category(db, data):
    row = TrainingCategory(**data.model_dump())
    db.add(row)
    commit(db)
    return row


def update_category(db, identifier, data):
    row = category(db, identifier)
    row.name = data.name
    commit(db)
    return row


def delete_category(db, identifier):
    row = category(db, identifier)
    if db.scalar(select(func.count()).select_from(TrainingProduct).where(TrainingProduct.category_id == identifier)):
        raise HTTPException(409, "Сначала переместите или удалите товары этой категории")
    db.delete(row)
    commit(db)


def product(db, identifier):
    row = db.get(TrainingProduct, identifier)
    if not row:
        raise HTTPException(404, "Товар не найден")
    return row


def products(db, query):
    statement = select(TrainingProduct)
    if query.category != "all":
        statement = statement.where(TrainingProduct.category_id == query.category)
    if query.min_price is not None:
        statement = statement.where(TrainingProduct.price_tiyn >= query.min_price)
    if query.max_price is not None:
        statement = statement.where(TrainingProduct.price_tiyn <= query.max_price)
    if query.q:
        # SQLite lower() не умеет всю кириллицу; для поиска нужны только названия.
        term = query.q.casefold()
        names = statement.with_only_columns(TrainingProduct.id, TrainingProduct.name)
        matching = [identifier for identifier, name in db.execute(names) if term in name.casefold()]
        statement = statement.where(TrainingProduct.id.in_(matching))
    total = db.scalar(select(func.count()).select_from(statement.subquery()))
    pages = max(1, ceil(total / query.page_size))
    page = min(query.page, pages)
    rows = db.scalars(statement.order_by(TrainingProduct.id).offset((page - 1) * query.page_size).limit(query.page_size))
    return {"items": list(rows), "total": total, "page": page, "page_size": query.page_size, "pages": pages}


def create_product(db, data):
    category(db, data.category_id)
    row = TrainingProduct(id="training-" + uuid4().hex, **data.model_dump(), snapshot={})
    db.add(row)
    commit(db)
    return row


def update_product(db, identifier, data):
    row = product(db, identifier)
    values = data.model_dump(exclude_unset=True)
    if "category_id" in values:
        category(db, values["category_id"])
    for key, value in values.items():
        setattr(row, key, value)
    commit(db)
    return row


def delete_product(db, identifier):
    db.delete(product(db, identifier))
    commit(db)


def cart(db, user):
    rows = db.execute(select(CartItem, TrainingProduct).join(TrainingProduct).where(CartItem.user_id == user.id).order_by(CartItem.id))
    items = [{"id": line.id, "product": item, "quantity": line.quantity, "subtotal_tiyn": line.quantity * item.price_tiyn}
             for line, item in rows]
    return {"items": items, "total_tiyn": sum(item["subtotal_tiyn"] for item in items)}


def add_cart_item(db, user, data):
    product(db, data.product_id)
    row = db.scalar(select(CartItem).where(CartItem.user_id == user.id, CartItem.product_id == data.product_id))
    if row:
        if row.quantity + data.quantity > 99:
            raise HTTPException(422, "В одной позиции допустимо от 1 до 99 единиц")
        row.quantity += data.quantity
    else:
        db.add(CartItem(user_id=user.id, product_id=data.product_id, quantity=data.quantity))
    commit(db)
    return cart(db, user)


def cart_item(db, user, identifier):
    row = db.scalar(select(CartItem).where(CartItem.id == identifier, CartItem.user_id == user.id))
    if not row:
        raise HTTPException(404, "Позиция вашей корзины не найдена")
    return row


def update_cart_item(db, user, identifier, data):
    cart_item(db, user, identifier).quantity = data.quantity
    commit(db)
    return cart(db, user)


def delete_cart_item(db, user, identifier):
    db.delete(cart_item(db, user, identifier))
    commit(db)


def cart_revision(cart_data):
    lines = [(row["product"].id, row["product"].name, row["product"].price_tiyn, row["quantity"])
             for row in cart_data["items"]]
    return sha256(json.dumps(lines, ensure_ascii=False).encode("utf-8")).hexdigest()


def checkout(db, user, *, expected_revision=None):
    # SQLite сериализует оформление: повторный запрос после первого увидит пустую корзину.
    # Чтение пользователя могло открыть транзакцию, поэтому начинаем write-транзакцию явно.
    user_id = user.id
    db.rollback()
    if db.bind.dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    try:
        current = cart(db, user)
        if not current["items"]:
            raise HTTPException(409, "Корзина пуста")
        if expected_revision is not None and cart_revision(current) != expected_revision:
            raise HTTPException(409, "Состав или цена заказа изменились. Проверьте итог перед оформлением.")
        order = Order(user_id=user_id, total_tiyn=current["total_tiyn"])
        db.add(order)
        db.flush()
        for line in current["items"]:
            item = line["product"]
            db.add(OrderItem(order_id=order.id, product_id=item.id, name=item.name,
                             price_tiyn=item.price_tiyn, quantity=line["quantity"]))
        db.execute(delete(CartItem).where(CartItem.user_id == user_id))
        db.commit()
        db.refresh(order)
        return order
    except Exception:
        db.rollback()
        raise


def orders(db, user):
    return list(db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc())))


def order(db, user, identifier):
    row = db.scalar(select(Order).where(Order.id == identifier, Order.user_id == user.id))
    if not row:
        raise HTTPException(404, "Заказ не найден")
    return row

"""Таблицы справочника, магазина и регистрации."""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class Medicine(Base):
    __tablename__ = "medicines"
    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    name: Mapped[str] = mapped_column(String(500), index=True)
    category: Mapped[str] = mapped_column(String(60), index=True)
    position: Mapped[int] = mapped_column(Integer)
    # Исходная форма записи сохраняется полностью, включая происхождение и неизвестный Rx.
    data: Mapped[dict] = mapped_column(JSON)


class Pharmacy(Base):
    __tablename__ = "pharmacies"
    id: Mapped[int] = mapped_column(primary_key=True)
    city: Mapped[str] = mapped_column(String(120), index=True)
    source_id: Mapped[str] = mapped_column(String(160))
    data: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("city", "source_id"),)


class TrainingCategory(Base):
    __tablename__ = "training_categories"
    id: Mapped[str] = mapped_column(String(60), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)


class TrainingProduct(Base):
    __tablename__ = "training_products"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    category_id: Mapped[str] = mapped_column(ForeignKey("training_categories.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    price_tiyn: Mapped[int] = mapped_column(Integer)
    # Это происхождение копии, не связь наличия и не ссылка корзины на реальное лекарство.
    source_medicine_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (CheckConstraint("price_tiyn > 0", name="positive_training_price"),)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(254), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="buyer")
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (CheckConstraint("role IN ('buyer', 'admin')"),)


class PendingRegistration(Base):
    __tablename__ = "pending_registrations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    username: Mapped[str] = mapped_column(String(80))
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))
    code_digest: Mapped[str] = mapped_column(String(64))
    sent_at: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[int] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class CartItem(Base):
    __tablename__ = "cart_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("training_products.id", ondelete="CASCADE"))
    quantity: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("user_id", "product_id"), CheckConstraint("quantity BETWEEN 1 AND 99"))


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    total_tiyn: Mapped[int] = mapped_column(Integer)
    items: Mapped[list["OrderItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[str | None] = mapped_column(ForeignKey("training_products.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(500))
    price_tiyn: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("price_tiyn > 0"), CheckConstraint("quantity BETWEEN 1 AND 99"))

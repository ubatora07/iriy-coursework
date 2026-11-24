"""Учебные товары и категории."""
from sqlalchemy import JSON, CheckConstraint, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


CATALOG_PRODUCT_PREFIX = "training-catalog-"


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

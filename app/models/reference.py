"""Таблицы справочника лекарств и аптек."""
from sqlalchemy import JSON, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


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

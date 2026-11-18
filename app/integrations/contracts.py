"""Данные, возвращаемые справочником и помощником через публичный API."""
from typing import Literal

from pydantic import BaseModel, ConfigDict


class ReferenceError(BaseModel):
    error: str
    code: str


class DirectoryStatus(BaseModel):
    provider: Literal["openstreetmap"]
    pricesConnected: bool
    stockConnected: bool


class PharmacyRecord(BaseModel):
    # У разных источников бывают дополнительные сведения о точности адреса.
    model_config = ConfigDict(extra="allow")
    id: str
    name: str
    address: str | None = None
    lat: float | None = None
    lon: float | None = None
    distanceKm: float | None = None
    hours: str | None = None
    openNow: bool | None = None
    phone: str | None = None
    website: str | None = None
    mapUrl: str | None = None
    sourceUrl: str | None = None


class PharmacyDirectory(BaseModel):
    provider: str
    items: list[PharmacyRecord]
    total: int
    complete: bool
    coverage: str
    updatedAt: str | None
    sourceUrl: str | None


class InstructionSection(BaseModel):
    title: str
    text: str


class MedicineDetails(BaseModel):
    description: str
    rx: bool | None
    sourceUrl: str
    sourceName: str
    sections: list[InstructionSection]
    ingredient: str | None = None
    manufacturer: str | None = None
    instructionUrl: str | None = None


class AssistantStatus(BaseModel):
    enabled: bool
    provider: Literal["openai"]


class ReplySource(BaseModel):
    id: str
    url: str | None


class AssistantReply(BaseModel):
    text: str
    choices: list[str]
    productIds: list[str]
    purpose: Literal["options", "information", "none"]
    urgency: Literal["routine", "consult", "urgent"]
    note: str
    sources: list[ReplySource]
    provider: Literal["openai"]

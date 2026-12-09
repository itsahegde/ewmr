from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Token(ORMModel):
    access_token: str
    token_type: str = "bearer"


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    username: str = Field(min_length=1, max_length=100)
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=12, max_length=128)
    roles: list[str] = Field(default_factory=lambda: ["READER"])


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    username: str | None = Field(default=None, min_length=1, max_length=100)
    email: EmailStr | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=12, max_length=128)
    roles: list[str] | None = None


class UserOut(ORMModel):
    id: int
    name: str
    username: str
    email: str
    roles: list[str]
    created_at: datetime
    updated_at: datetime


class SiteCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: str = Field(min_length=1, max_length=100)
    address: str | None = Field(default=None, max_length=500)


class SiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    code: str | None = Field(default=None, min_length=1, max_length=100)
    address: str | None = Field(default=None, max_length=500)


class SiteOut(ORMModel):
    id: int
    name: str
    code: str
    address: str | None
    created_at: datetime
    updated_at: datetime


class MeterCreate(BaseModel):
    site_id: int = Field(gt=0)
    meter_type_id: int = Field(gt=0)
    meter_number: str = Field(min_length=1, max_length=100)


class MeterUpdate(BaseModel):
    site_id: int | None = Field(default=None, gt=0)
    meter_type_id: int | None = Field(default=None, gt=0)
    meter_number: str | None = Field(default=None, min_length=1, max_length=100)


class MeterOut(ORMModel):
    id: int
    site_id: int
    meter_type_id: int
    meter_number: str
    qr_token: UUID
    created_at: datetime
    updated_at: datetime

class MeterScanOut(BaseModel):
    id: int
    qr_token: UUID
    meter_number: str
    site_id: int
    site_name: str
    site_code: str
    meter_type_id: int
    meter_type_name: str
    last_reading_value: Decimal | None = None
    last_reading_unit: str | None = None
    last_reading_timestamp: datetime | None = None

class MeterTypeOut(ORMModel):
    id: int
    name: str
    description: str | None


class MeterTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=255)


class ReadingCreate(BaseModel):
    meter_id: int = Field(gt=0)
    reading_value: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    reading_unit: str = Field(min_length=1, max_length=30)
    reading_timestamp: datetime
    ocr_value: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    ocr_confidence: Decimal | None = Field(default=None, ge=0, le=1, max_digits=5, decimal_places=4)

    @field_validator("reading_timestamp")
    @classmethod
    def timestamp_must_include_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reading_timestamp must include a timezone offset")
        return value


class ReadingUpdate(BaseModel):
    meter_id: int | None = Field(default=None, gt=0)
    reading_value: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    reading_unit: str | None = Field(default=None, min_length=1, max_length=30)
    reading_timestamp: datetime | None = None
    ocr_value: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    ocr_confidence: Decimal | None = Field(default=None, ge=0, le=1, max_digits=5, decimal_places=4)

    @field_validator("reading_timestamp")
    @classmethod
    def timestamp_must_include_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("reading_timestamp must include a timezone offset")
        return value


class ReadingOut(ORMModel):
    id: int
    meter_id: int
    captured_by: int
    reading_value: Decimal
    reading_unit: str
    reading_timestamp: datetime
    ocr_value: Decimal | None
    ocr_confidence: Decimal | None
    created_at: datetime
    updated_at: datetime


class CSVImportResult(BaseModel):
    imported: int
    reading_ids: list[int]


class CloudVisionResponseIn(BaseModel):
    response: dict[str, Any]


class CloudVisionResponseOut(BaseModel):
    reading_id: int
    response: dict[str, Any]

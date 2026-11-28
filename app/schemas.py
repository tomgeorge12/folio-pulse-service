from datetime import date as Date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AssetClassCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank")
        return value


class AssetClassUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank")
        return value

    @model_validator(mode="after")
    def reject_null_name(self):
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Name cannot be null")
        return self


class AssetClassRead(AssetClassCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    archived_at: datetime | None


class AccountCreate(BaseModel):
    asset_class_id: UUID
    name: str = Field(min_length=1, max_length=160)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    notes: str | None = None

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank")
        return value

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()


class AccountUpdate(BaseModel):
    asset_class_id: UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=160)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    notes: str | None = None

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank")
        return value

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else value

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        for field in ("asset_class_id", "name", "currency"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class AccountRead(AccountCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    archived_at: datetime | None


class TransactionCreate(BaseModel):
    date: Date
    type: Literal["invest", "withdrawal"]
    amount: Decimal = Field(gt=0, max_digits=20, decimal_places=4)
    comments: str | None = None


class TransactionRead(TransactionCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    account_id: UUID


class TransactionUpdate(BaseModel):
    date: Date | None = None
    type: Literal["invest", "withdrawal"] | None = None
    amount: Decimal | None = Field(default=None, gt=0, max_digits=20, decimal_places=4)
    comments: str | None = None

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        for field in ("date", "type", "amount"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ValuationCreate(BaseModel):
    date: Date
    total_value: Decimal = Field(ge=0, max_digits=20, decimal_places=4)
    comments: str | None = None


class ValuationRead(ValuationCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    account_id: UUID


class ValuationUpdate(BaseModel):
    date: Date | None = None
    total_value: Decimal | None = Field(default=None, ge=0, max_digits=20, decimal_places=4)
    comments: str | None = None

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        for field in ("date", "total_value"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class AccountMetricsRead(BaseModel):
    total_invested: Decimal
    total_value: Decimal | None
    total_gain: Decimal | None
    total_gain_percent: float | None
    change_in_gain: Decimal | None
    change_in_gain_percent: float | None
    xirr: float | None
    valuation_date: Date | None


class AccountSnapshotRead(BaseModel):
    valuation_date: Date
    total_invested: Decimal
    total_value: Decimal
    total_gain: Decimal
    total_gain_percent: float | None
    change_in_gain: Decimal | None
    change_in_gain_percent: float | None
    xirr: float | None


class AccountHistoryRead(BaseModel):
    account: AccountRead
    transactions: list[TransactionRead]
    valuations: list[ValuationRead]
    metrics: AccountMetricsRead
    snapshots: list[AccountSnapshotRead]

"""Public clinic registration contract and editable operational preferences."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator, model_validator

from app.schemas.organization import ConnectorType, LAUNCH_TIME_ZONES, OrganizationProfile, RequiredText

ClinicStatus = Literal["Draft", "Active", "Inactive", "Suspended"]
ClockTime = Annotated[str, StringConstraints(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class Shift(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: ClockTime
    end: ClockTime

    @model_validator(mode="after")
    def distinct_times(self):
        if self.start == self.end:
            raise ValueError("Opening and closing times must differ")
        return self


class ClinicPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    hours: dict[str, Shift | None] | None = None
    delay_threshold_minutes: int = Field(default=30, gt=0)
    consult_slot_minutes: int = Field(default=20, gt=0)
    cleaning_minutes: int = Field(default=10, gt=0)

    @field_validator("hours")
    @classmethod
    def complete_week(cls, value):
        if value is not None and set(value) != set(WEEK):
            raise ValueError("Specify all seven days and mark closed days explicitly")
        return value


class ClinicChannels(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    notify_sms: bool
    notify_email: bool
    notify_desktop: bool
    preferred_connector_types: list[ConnectorType]


class ClinicProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=100)]
    code: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{1,20}$")]
    org_id: RequiredText
    email: EmailStr
    phone: str
    address: RequiredText
    city: RequiredText
    state: RequiredText
    zip_code: RequiredText
    country: Literal["AE", "GB", "US"]
    time_zone: str
    status: ClinicStatus

    @field_validator("zip_code")
    @classmethod
    def actual_postal_code(cls, value):
        if value.casefold() in {"n/a", "na", "none", "unknown", "not applicable", "-", "00000"}:
            raise ValueError("Enter the verified postal code for this clinic")
        return value

    @field_validator("phone")
    @classmethod
    def international_phone(cls, value):
        return OrganizationProfile.normalize_international_phone(value)

    @model_validator(mode="after")
    def supported_zone(self):
        if self.time_zone not in LAUNCH_TIME_ZONES[self.country]:
            raise ValueError("Choose a supported time zone for the clinic country")
        return self


class ClinicCreate(ClinicProfile):
    postal_code_verified: Literal[True]
    status: Literal["Draft", "Active"]
    settings: ClinicPreferences = Field(default_factory=ClinicPreferences)


class ClinicUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    city: str | None = None
    state: str | None = None
    zip_code: str | None = None
    country: str | None = None
    time_zone: str | None = None
    channels: ClinicChannels | None = None
    settings: ClinicPreferences | None = None
    postal_code_verified: Literal[True] | None = None
    expected_version: int | None = Field(default=None, ge=1)

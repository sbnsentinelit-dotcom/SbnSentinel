"""MS-003 mandatory registration fields and approved launch regions."""
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, JsonValue, StringConstraints, ValidationInfo, field_validator
from pydantic_core import PydanticCustomError


# Country assignments from IANA zone.tab (2026f). US includes its regional and historical
# clock-rule distinctions. Territories with their own country codes have separate assignments.
LAUNCH_TIME_ZONES = {
    "AE": ("Asia/Dubai",),
    "GB": ("Europe/London",),
    "US": (
        "America/Adak", "America/Anchorage", "America/Boise", "America/Chicago",
        "America/Denver", "America/Detroit", "America/Indiana/Indianapolis",
        "America/Indiana/Knox", "America/Indiana/Marengo", "America/Indiana/Petersburg",
        "America/Indiana/Tell_City", "America/Indiana/Vevay", "America/Indiana/Vincennes",
        "America/Indiana/Winamac", "America/Juneau", "America/Kentucky/Louisville",
        "America/Kentucky/Monticello", "America/Los_Angeles", "America/Menominee",
        "America/Metlakatla", "America/New_York", "America/Nome", "America/North_Dakota/Beulah",
        "America/North_Dakota/Center", "America/North_Dakota/New_Salem", "America/Phoenix",
        "America/Sitka", "America/Yakutat", "Pacific/Honolulu",
    ),
}

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class OrganizationProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=100)]
    legal_name: RequiredText
    display_name: RequiredText
    organization_code: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{1,20}$")]
    contact_person: RequiredText
    contact_email: EmailStr
    contact_phone: str
    country: Literal["AE", "GB", "US"]
    time_zone: str
    status: Literal["Draft", "Active", "Suspended", "Archived"]

    @field_validator("contact_phone")
    @classmethod
    def normalize_international_phone(cls, value: str) -> str:
        number = re.sub(r"(?<=[0-9])[\s-]+(?=[0-9])", "", value.strip())
        if not re.fullmatch(r"\+[1-9][0-9]{1,14}", number):
            raise PydanticCustomError(
                "international_phone",
                "Enter + followed by the country code and number, up to 15 digits. For example, +971 50 123 4567.",
            )
        return number

    @field_validator("time_zone")
    @classmethod
    def zone_belongs_to_country(cls, value: str, info: ValidationInfo) -> str:
        country = info.data.get("country")
        if country and value not in LAUNCH_TIME_ZONES[country]:
            raise ValueError("Choose a supported time zone for this country")
        return value


class OrganizationCreate(OrganizationProfile):
    status: Literal["Draft", "Active"]
    address: str | None = None


class OrganizationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = None
    legal_name: str | None = None
    display_name: str | None = None
    organization_code: str | None = None
    contact_person: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    address: str | None = None
    country: str | None = None
    time_zone: str | None = None


ConnectorType = Literal["EHR System", "EHR API", "CRM", "Developer API"]


class OrganizationPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    language: Literal["en"]
    date_format: Literal["YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY"]
    time_format: Literal["12h", "24h"]
    notify_email: bool
    notify_sms: bool
    notify_desktop: bool
    notify_copay: bool
    preferred_connector_types: list[ConnectorType]

    @field_validator("preferred_connector_types")
    @classmethod
    def distinct_types(cls, values):
        return sorted(set(values))

    @classmethod
    def stored_values(cls, row):
        # Preserve legacy values so an administrator can review and correct them.
        return {key: getattr(row, key) for key in cls.model_fields}


class PreferenceUpdate(OrganizationPreferences):
    previous: dict[str, JsonValue] | None = None

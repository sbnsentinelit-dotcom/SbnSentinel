"""Clinic patient-flow policy: the values the Patient Flow calculation uses (one place, versioned)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class PatientFlowPolicy:
    policy_id: str = "POL-PATIENT-FLOW"
    version: str = "1"
    utc_offset_minutes: int = 240          # clinic time zone: UAE (UTC+4, no daylight saving)
    timezone_label: str = "UAE"
    delay_threshold_minutes: int = 30      # waiting longer than this since arrival = Delayed
    cleaning_minutes: int = 10             # a room is cleaned for this long after a consultation
    consult_slot_minutes: int = 20         # a consultation longer than this is running late
    open_hour: int = 8                     # clinic hours (local)
    close_hour: int = 20
    feed_fresh_minutes: int = 5            # the queue is "synced" if an event arrived this recently

    zone: str | None = None
    hours: dict | None = None

    def to_utc(self, local_dt: datetime) -> datetime:
        if self.zone:
            return local_dt.replace(tzinfo=ZoneInfo(self.zone)).astimezone(timezone.utc).replace(tzinfo=None)
        return local_dt - self.offset

    def open_state(self, utc_dt: datetime) -> str:
        if self.hours is None:
            return "Hours not configured"
        from app.schemas.clinic import WEEK
        local = self.to_local(utc_dt)
        for day in (local.date(), local.date() - timedelta(days=1)):
            shift = self.hours.get(WEEK[day.weekday()])
            if shift:
                start = datetime.combine(day, time.fromisoformat(shift["start"]))
                end = datetime.combine(day, time.fromisoformat(shift["end"]))
                if end <= start:
                    end += timedelta(days=1)
                if start <= local < end:
                    return "Open"
        return "Closed"

    @property
    def offset(self) -> timedelta:
        return timedelta(minutes=self.utc_offset_minutes)

    def to_local(self, utc_dt: datetime) -> datetime:
        if self.zone:
            return utc_dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(self.zone)).replace(tzinfo=None)
        return utc_dt + self.offset

    def local_date(self, utc_dt: datetime) -> date:
        return self.to_local(utc_dt).date()


DEFAULT_FLOW_POLICY = PatientFlowPolicy()


def local_midnight_utc(day: date, policy: PatientFlowPolicy = DEFAULT_FLOW_POLICY) -> datetime:
    """UTC instant of the clinic's local midnight that starts `day`."""
    return policy.to_utc(datetime.combine(day, time.min))


def clinic_policy(db, clinic_id):
    """An explicit clinic zone controls its calendar; unverified legacy configuration keeps the prior policy."""
    from app.models.clinic import ClinicModel, ClinicSettings
    clinic = db.get(ClinicModel, clinic_id)
    if not clinic or not clinic.time_zone:
        return DEFAULT_FLOW_POLICY
    row = db.get(ClinicSettings, clinic_id)
    params = {k: getattr(row, k) for k in ("delay_threshold_minutes", "cleaning_minutes", "consult_slot_minutes",
                                           "hours")} if row else {}
    return PatientFlowPolicy(zone=clinic.time_zone, timezone_label=clinic.time_zone, **params)

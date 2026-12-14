import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class DoctorOut(BaseModel):
    id: uuid.UUID
    full_name: str
    specialty: str
    slot_minutes: int
    bio: str | None = None


class SlotOut(BaseModel):
    start_time: datetime
    end_time: datetime


class AppointmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doctor_id: uuid.UUID
    start_time: datetime
    reason: str | None = Field(default=None, max_length=1000)


class AppointmentReschedule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_time: datetime


class AppointmentOut(BaseModel):
    id: uuid.UUID
    doctor_id: uuid.UUID
    doctor_name: str | None = None
    patient_id: uuid.UUID
    patient_name: str | None = None
    start_time: datetime
    end_time: datetime
    status: str
    reason: str | None = None
    created_via: str


class TimeBlockCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_time: datetime
    end_time: datetime
    reason: str | None = Field(default=None, max_length=500)


class TimeBlockOut(BaseModel):
    id: uuid.UUID
    doctor_id: uuid.UUID
    start_time: datetime
    end_time: datetime
    reason: str | None = None


class WorkingHourItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weekday: int = Field(ge=0, le=6)
    start_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")


class WorkingHoursUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[WorkingHourItem]


class WorkingHourOut(BaseModel):
    id: uuid.UUID
    weekday: int
    start_time: str
    end_time: str


class SummaryOut(BaseModel):
    appointment_id: uuid.UUID
    summary_text: str
    model: str
    created_at: datetime

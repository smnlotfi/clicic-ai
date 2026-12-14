import uuid
from pydantic import BaseModel, ConfigDict, Field


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=2, max_length=200)
    phone: str | None = Field(default=None, max_length=32)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class UserResponse(BaseModel):
    user_id: uuid.UUID
    role: str
    full_name: str
    patient_id: uuid.UUID | None = None
    doctor_id: uuid.UUID | None = None


class AuthMessageResponse(BaseModel):
    message: str
    user: UserResponse | None = None

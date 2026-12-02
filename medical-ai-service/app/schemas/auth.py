from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator, field_serializer


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=128)


class UserLogin(BaseModel):
    username: str
    password: str


class UserRead(BaseModel):
    id: int
    username: str
    role: str
    team_value: str
    is_active: bool
    created_at: datetime
    is_guest: bool = False
    guest_expires_at: datetime | None = None

    @field_validator("is_guest", mode="before")
    @classmethod
    def default_guest_identity(cls, value):
        return False if value is None else value

    @field_serializer("guest_expires_at")
    def serialize_guest_expiry(self, value):
        return value.replace(tzinfo=timezone.utc).isoformat() if value else None

    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead

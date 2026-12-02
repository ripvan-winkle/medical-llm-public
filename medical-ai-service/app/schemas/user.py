from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.permission_service import validate_role, validate_team_value


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    role: str = Field(min_length=1)
    team_value: str = Field(min_length=1)

    @field_validator("role")
    @classmethod
    def role_must_be_valid(cls, value: str) -> str:
        return validate_role(value)

    @field_validator("team_value")
    @classmethod
    def team_must_be_valid(cls, value: str) -> str:
        return validate_team_value(value)


class UserRead(BaseModel):
    id: int
    username: str
    role: str
    team_value: str
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UpdateUserRequest(BaseModel):
    role: str | None = Field(default=None, min_length=1)
    team_value: str | None = Field(default=None, min_length=1)

    @field_validator("role")
    @classmethod
    def role_must_be_valid(cls, value: str | None) -> str | None:
        if value is not None:
            return validate_role(value)
        return value

    @field_validator("team_value")
    @classmethod
    def team_must_be_valid(cls, value: str | None) -> str | None:
        if value is not None:
            return validate_team_value(value)
        return value


class UpdateRoleRequest(BaseModel):
    role: str = Field(min_length=1)

    @field_validator("role")
    @classmethod
    def role_must_be_valid(cls, value: str) -> str:
        return validate_role(value)


class UpdateTeamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team_value: str = Field(min_length=1)

    @field_validator("team_value")
    @classmethod
    def team_must_be_valid(cls, value: str) -> str:
        return validate_team_value(value)

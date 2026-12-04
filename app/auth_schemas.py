from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


Username = Annotated[str, Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]
NewPassword = Annotated[str, Field(min_length=15, max_length=256)]


class AuthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(AuthInput):
    username: Username
    email: EmailStr
    password: NewPassword

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username_spacing(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value


class LoginRequest(AuthInput):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username_spacing(cls, value: str) -> str:
        return value.strip()


class EmailRequest(AuthInput):
    email: EmailStr

class VerifyEmailRequest(AuthInput):
    token: str = Field(min_length=20, max_length=256)


class ResetPasswordRequest(AuthInput):
    token: str = Field(min_length=20, max_length=256)
    new_password: NewPassword


class ProfileUpdateRequest(AuthInput):
    username: Username | None = None
    email: EmailStr | None = None
    current_password: str = Field(min_length=1, max_length=256)

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username_spacing(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def require_profile_change(self):
        if self.username is None and self.email is None:
            raise ValueError("Provide a username or email to update")
        return self


class ChangePasswordRequest(AuthInput):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: NewPassword


class UserProfileResponse(BaseModel):
    id: str
    username: str
    email: str | None
    email_verified: bool
    pending_email: str | None
    created_at: str


class AuthMessageResponse(BaseModel):
    message: str


class LoginResponse(BaseModel):
    user: UserProfileResponse
    csrf_token: str


class CsrfResponse(BaseModel):
    csrf_token: str


class ProfileUpdateResponse(BaseModel):
    user: UserProfileResponse
    message: str

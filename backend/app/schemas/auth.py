from pydantic import BaseModel, EmailStr, Field


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    id: int
    email: EmailStr
    full_name: str
    role: str
    is_active: bool
    department: str | None = None
    designation: str | None = None
    permissions: dict[str, str] = {}

    model_config = {"from_attributes": True}


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=1, max_length=128)


class ForgotPasswordEmail(BaseModel):
    email: EmailStr


class ForgotPasswordOtp(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=6, max_length=6)


class PasswordReset(BaseModel):
    reset_token: str
    new_password: str = Field(min_length=1, max_length=128)


class MessageOut(BaseModel):
    message: str


class ResetTokenOut(BaseModel):
    reset_token: str
    message: str = "OTP verified"


class PasswordChangedOut(BaseModel):
    message: str
    # Earlier tokens stop working after a password change; the caller keeps going with this one.
    access_token: str
    token_type: str = "bearer"

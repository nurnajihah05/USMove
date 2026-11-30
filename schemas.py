import re
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from models import UserRole, VerificationStatus


# --- UC01: Registration & Email Verification ---
class UserRegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=64)
    confirm_password: str
    intended_role: UserRole = UserRole.PASSENGER  # Passenger or Driver

    @field_validator("email")
    @classmethod
    def validate_usm_email(cls, v: str) -> str:
        email_lower = v.strip().lower()
        if not email_lower.endswith("@student.usm.my"):
            raise ValueError("Registration is restricted to official @student.usm.my email addresses.")
        return email_lower

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not re.search(r"[A-Z]", v) or not re.search(r"[a-z]", v) or not re.search(r"\d", v):
            raise ValueError("Password must be at least 8 characters and include uppercase, lowercase, and a number.")
        return v

    @model_validator(mode="after")
    def passwords_match(self):
        if self.password != self.confirm_password:
            raise ValueError("Password and confirm password do not match.")
        return self


class EmailVerifyRequest(BaseModel):
    email: EmailStr
    otp_code: str = Field(..., min_length=6, max_length=6)


# --- UC02: Login ---
class UserLoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    full_name: str
    role: UserRole


# --- UC03 & UC04: View & Update Profile ---
class UserProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    phone_number: Optional[str] = Field(None, pattern=r"^01\d{8,9}$")


class VehicleResponse(BaseModel):
    vehicle_id: int
    car_model: str
    licence_plate: str
    max_seats: int

    class Config:
        from_attributes = True


class DriverDocResponse(BaseModel):
    doc_id: int
    driving_licence_path: str
    road_tax_path: str
    status: VerificationStatus
    admin_remark: Optional[str] = None

    class Config:
        from_attributes = True


class UserProfileResponse(BaseModel):
    user_id: int
    full_name: str
    email: str
    phone_number: Optional[str]
    role: UserRole
    is_verified: bool
    vehicle: Optional[VehicleResponse] = None
    documents: Optional[DriverDocResponse] = None

    class Config:
        from_attributes = True


# --- UC05: Register Vehicle Details ---
class VehicleRegisterRequest(BaseModel):
    car_model: str = Field(..., min_length=2, max_length=100)
    licence_plate: str = Field(..., min_length=2, max_length=20)
    max_seats: int = Field(..., ge=1, le=7, description="Positive whole number within configured limit (1-7)")

    @field_validator("licence_plate")
    @classmethod
    def normalize_plate(cls, v: str) -> str:
        return v.strip().upper().replace(" ", "")


# --- UC07: Admin Document Review ---
class DocumentReviewRequest(BaseModel):
    action: str = Field(..., pattern="^(approve|reject)$")
    remark: Optional[str] = None

    @model_validator(mode="after")
    def require_remark_on_reject(self):
        if self.action == "reject" and (not self.remark or not self.remark.strip()):
            raise ValueError("A remark is required when rejecting driver documents.")
        return self
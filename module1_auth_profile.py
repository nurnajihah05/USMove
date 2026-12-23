import os
import uuid
from datetime import datetime, timedelta
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from database import get_db
from models import DriverDocument, User, UserRole, Vehicle, VerificationStatus
from schemas import (
    DocumentReviewRequest,
    DriverDocResponse,
    EmailVerifyRequest,
    TokenResponse,
    UserLoginRequest,
    UserProfileResponse,
    UserProfileUpdateRequest,
    UserRegisterRequest,
    VehicleRegisterRequest,
    VehicleResponse,
)
from security import (
    create_access_token,
    generate_otp,
    get_current_user,
    hash_password,
    require_roles,
    revoke_token,
    security_scheme,
    send_verification_email,
    verify_password,
)

router = APIRouter(prefix="/api", tags=["Module 1: Authentication & Profile Management"])

UPLOAD_DIR = "uploads/driver_docs"
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf"}
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB per document


def promote_pending_driver_applicants(db: Session) -> None:
    applicants = (
        db.query(User)
        .join(DriverDocument, User.user_id == DriverDocument.user_id)
        .filter(
            User.role == UserRole.PASSENGER,
            DriverDocument.status.in_([VerificationStatus.PENDING, VerificationStatus.APPROVED]),
        )
        .all()
    )
    if applicants:
        for applicant in applicants:
            applicant.role = UserRole.DRIVER
        db.commit()


# ==============================================================================
# UC01: USM Student Registration & Email Ownership Verification
# ==============================================================================
@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register_student(payload: UserRegisterRequest, db: Session = Depends(get_db)):
    if payload.intended_role == UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator accounts cannot be self-registered.",
        )

    existing_user = db.query(User).filter(User.email == payload.email).first()
    if existing_user and existing_user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This @student.usm.my email is already registered.",
        )

    otp = generate_otp()
    expiry = datetime.utcnow() + timedelta(minutes=15)

    if existing_user and not existing_user.is_verified:
        existing_user.full_name = payload.full_name.strip()
        existing_user.password_hash = hash_password(payload.password)
        existing_user.role = payload.intended_role
        existing_user.otp_code = otp
        existing_user.otp_expires_at = expiry
        db.commit()
        db.refresh(existing_user)
        user_record = existing_user
    else:
        user_record = User(
            full_name=payload.full_name.strip(),
            email=payload.email,
            password_hash=hash_password(payload.password),
            role=payload.intended_role,
            is_verified=False,
            otp_code=otp,
            otp_expires_at=expiry,
        )
        db.add(user_record)
        db.commit()
        db.refresh(user_record)

    send_verification_email(user_record.email, otp)

    role_note = (
        " After verifying and logging in, complete your vehicle & licence upload for Admin approval."
        if payload.intended_role == UserRole.DRIVER
        else ""
    )

    return {
        "message": f"Registration successful! Your USM verification OTP is: {otp}.{role_note}",
        "email": user_record.email,
        "intended_role": payload.intended_role.value,
        "demo_otp": otp,
    }


@router.post("/auth/verify-email", status_code=status.HTTP_200_OK)
def verify_email_ownership(payload: EmailVerifyRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")

    if user.is_verified:
        return {"message": "Account is already verified. You may now log in."}

    if not user.otp_code or user.otp_code != payload.otp_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification code.")

    if user.otp_expires_at and datetime.utcnow() > user.otp_expires_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification code has expired.")

    user.is_verified = True
    user.otp_code = None
    user.otp_expires_at = None
    db.commit()

    return {"message": "USM email verified successfully. Your account is now active."}


# ==============================================================================
# UC02: Secure Login & Logout
# ==============================================================================
@router.post("/auth/login", response_model=TokenResponse)
def login_user(payload: UserLoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()

    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your @student.usm.my email before logging in.",
        )

    if user.role != UserRole.ADMIN and user.suspended_until and user.suspended_until > datetime.utcnow():
        reason = user.suspension_reason or "A review requires administrator attention."
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Your account is suspended until {user.suspended_until.isoformat()} ({reason})",
        )

    token = create_access_token(user_id=user.user_id, role=user.role.value)
    return TokenResponse(
        access_token=token,
        user_id=user.user_id,
        full_name=user.full_name,
        role=user.role,
    )


@router.post("/auth/logout", status_code=status.HTTP_200_OK)
def logout_user(
        credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
        current_user: User = Depends(get_current_user),
):
    revoke_token(credentials.credentials)
    return {"message": f"User {current_user.email} logged out successfully."}


# ==============================================================================
# UC03 & UC04: View & Update User Profile
# ==============================================================================
@router.get("/users/me", response_model=UserProfileResponse)
def view_user_profile(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/users/me", response_model=UserProfileResponse)
def update_user_profile(
        payload: UserProfileUpdateRequest,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
):
    if payload.full_name is not None:
        current_user.full_name = payload.full_name.strip()
    if payload.phone_number is not None:
        current_user.phone_number = payload.phone_number

    db.commit()
    db.refresh(current_user)
    return current_user


# ==============================================================================
# UC05: Register Vehicle Details (Driver Onboarding)
# ==============================================================================
@router.post("/drivers/vehicle", response_model=VehicleResponse, status_code=status.HTTP_201_CREATED)
def register_vehicle_details(
        payload: VehicleRegisterRequest,
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.PASSENGER, UserRole.DRIVER])),
):
    plate_exists = (
        db.query(Vehicle)
        .filter(Vehicle.licence_plate == payload.licence_plate, Vehicle.user_id != current_user.user_id)
        .first()
    )
    if plate_exists:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This licence plate is already registered to another vehicle.",
        )

    vehicle = db.query(Vehicle).filter(Vehicle.user_id == current_user.user_id).first()
    if vehicle:
        vehicle.car_model = payload.car_model.strip()
        vehicle.licence_plate = payload.licence_plate
        vehicle.max_seats = payload.max_seats
    else:
        vehicle = Vehicle(
            user_id=current_user.user_id,
            car_model=payload.car_model.strip(),
            licence_plate=payload.licence_plate,
            max_seats=payload.max_seats,
        )
        db.add(vehicle)

    current_user.role = UserRole.DRIVER
    db.commit()
    db.refresh(vehicle)
    return vehicle


# ==============================================================================
# UC06: Upload Driving Licence & Road Tax Documents
# ==============================================================================
async def _validate_and_save_file(upload_file: UploadFile, prefix: str, user_id: int) -> str:
    ext = os.path.splitext(upload_file.filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{ext}'. Allowed formats: JPG, PNG, PDF.",
        )

    contents = await upload_file.read()
    if len(contents) == 0 or len(contents) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must not be empty and must be 5 MB or smaller.",
        )

    os.makedirs(UPLOAD_DIR, exist_ok=True)
    filename = f"user_{user_id}_{prefix}_{uuid.uuid4().hex[:8]}{ext}"
    file_path = os.path.join(UPLOAD_DIR, filename)

    with open(file_path, "wb") as f:
        f.write(contents)

    return file_path.replace("\\", "/")


@router.post("/drivers/documents", response_model=DriverDocResponse, status_code=status.HTTP_201_CREATED)
async def upload_driver_documents(
        driving_licence: UploadFile = File(...),
        road_tax: UploadFile = File(...),
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.PASSENGER, UserRole.DRIVER])),
):
    if not current_user.vehicle:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please register your vehicle details before uploading driver documents.",
        )

    licence_path = await _validate_and_save_file(driving_licence, "licence", current_user.user_id)
    road_tax_path = await _validate_and_save_file(road_tax, "roadtax", current_user.user_id)

    doc_record = db.query(DriverDocument).filter(DriverDocument.user_id == current_user.user_id).first()
    if doc_record:
        doc_record.driving_licence_path = licence_path
        doc_record.road_tax_path = road_tax_path
        doc_record.status = VerificationStatus.PENDING
        doc_record.admin_remark = None
        doc_record.submitted_at = datetime.utcnow()
        doc_record.reviewed_at = None
    else:
        doc_record = DriverDocument(
            user_id=current_user.user_id,
            driving_licence_path=licence_path,
            road_tax_path=road_tax_path,
            status=VerificationStatus.PENDING,
        )
        db.add(doc_record)

    current_user.role = UserRole.DRIVER
    db.commit()
    db.refresh(doc_record)
    return doc_record


# ==============================================================================
# Secure Document Viewer (Document Owner & System Administrator Only)
# ==============================================================================
@router.get("/drivers/documents/{driver_user_id}/{doc_type}")
def view_driver_document_file(
        driver_user_id: int,
        doc_type: str,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
):
    if current_user.role != UserRole.ADMIN and current_user.user_id != driver_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Driver documents are visible only to the owner and System Administrator.",
        )

    doc_record = db.query(DriverDocument).filter(DriverDocument.user_id == driver_user_id).first()
    if not doc_record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Documents not found.")

    if doc_type == "licence":
        file_path = doc_record.driving_licence_path
    elif doc_type == "roadtax":
        file_path = doc_record.road_tax_path
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid document type.")

    if not os.path.exists(file_path):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found on server.")

    return FileResponse(file_path)


# ==============================================================================
# UC07: Administrator Review (Approve / Reject Driver Documents)
# ==============================================================================
@router.get("/admin/driver-reviews", response_model=List[UserProfileResponse])
def list_pending_driver_reviews(
        db: Session = Depends(get_db),
        admin_user: User = Depends(require_roles([UserRole.ADMIN])),
):
    pending_users = (
        db.query(User)
        .join(DriverDocument, User.user_id == DriverDocument.user_id)
        .filter(DriverDocument.status == VerificationStatus.PENDING)
        .all()
    )
    return pending_users


@router.patch("/admin/driver-reviews/{driver_user_id}", response_model=DriverDocResponse)
def review_driver_documents(
        driver_user_id: int,
        payload: DocumentReviewRequest,
        db: Session = Depends(get_db),
        admin_user: User = Depends(require_roles([UserRole.ADMIN])),
):
    driver_user = db.query(User).filter(User.user_id == driver_user_id).first()
    if not driver_user or not driver_user.documents:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Driver document submission not found.",
        )

    doc_record = driver_user.documents
    doc_record.reviewed_at = datetime.utcnow()

    if payload.action == "approve":
        doc_record.status = VerificationStatus.APPROVED
        doc_record.admin_remark = payload.remark or "Approved by administrator."
        driver_user.role = UserRole.DRIVER
    else:
        doc_record.status = VerificationStatus.REJECTED
        doc_record.admin_remark = payload.remark
        driver_user.role = UserRole.PASSENGER

    db.commit()
    db.refresh(doc_record)
    return doc_record
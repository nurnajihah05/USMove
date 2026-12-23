import random
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from typing import List, Set

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from database import get_db
from models import User, UserRole

SECRET_KEY = "CHANGE_THIS_TO_A_LONG_RANDOM_SECRET_KEY_FOR_USMOVE"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 120

security_scheme = HTTPBearer()
REVOKED_TOKENS: Set[str] = set()  # Tracks logged-out tokens until expiration


# --- Password Hashing (Salted bcrypt) ---
def hash_password(plain_password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))


# --- JWT Access Token ---
def create_access_token(user_id: int, role: str) -> str:
    expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": str(user_id), "role": role, "exp": expire}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def revoke_token(token: str) -> None:
    REVOKED_TOKENS.add(token)


# --- Current User & RBAC Dependency Guards ---
def get_current_user(
        credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
        db: Session = Depends(get_db),
) -> User:
    token = credentials.credentials
    if token in REVOKED_TOKENS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has been logged out.")

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload.get("sub"))
    except (jwt.PyJWTError, TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired authentication token.")

    user = db.query(User).filter(User.user_id == user_id).first()
    if not user or not user.is_verified:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account not found or unverified.")
    if user.role != UserRole.ADMIN and user.suspended_until and user.suspended_until > datetime.utcnow():
        reason = user.suspension_reason or "A review requires administrator attention."
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Your account is suspended until {user.suspended_until.isoformat()} ({reason})",
        )
    return user


def require_roles(allowed_roles: List[UserRole]):
    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required role: {[r.value for r in allowed_roles]}",
            )
        return current_user

    return role_checker


# --- OTP Generator & USM Email Sender ---
def generate_otp() -> str:
    return f"{random.randint(100000, 999999)}"


def send_verification_email(recipient_email: str, otp_code: str) -> None:
    """
    Sends 6-digit OTP via SMTP. Prints to console during local development
    if SMTP credentials are not configured yet.
    """
    print(f"[USMove Email Service] Verification OTP for {recipient_email}: {otp_code}")

    # Uncomment and configure SMTP credentials for live email delivery:
    # msg = EmailMessage()
    # msg["Subject"] = "USMove Account Verification Code"
    # msg["From"] = "noreply@usmove.usm.my"
    # msg["To"] = recipient_email
    # msg.set_content(f"Your USMove verification code is: {otp_code}. It expires in 15 minutes.")
    # with smtplib.SMTP("smtp.gmail.com", 587) as server:
    #     server.starttls()
    #     server.login("your_smtp_email@gmail.com", "your_app_password")
    #     server.send_message(msg)
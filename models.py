import enum
from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Enum, ForeignKey, Text, Float, Numeric, CheckConstraint
from sqlalchemy.orm import relationship
from database import Base


class UserRole(str, enum.Enum):
    PASSENGER = "Passenger"
    DRIVER = "Driver"
    ADMIN = "System Administrator"


class VerificationStatus(str, enum.Enum):
    NOT_SUBMITTED = "Not Submitted"
    PENDING = "Pending Review"
    APPROVED = "Approved"
    REJECTED = "Rejected"

# MODULE 2 / MODULE 3 SHARED ENUMS

class TripStatus(str, enum.Enum):
    PUBLISHED = "Published"
    CANCELLED = "Canceled"
    COMPLETED = "Completed"

class BookingStatus(str, enum.Enum):
    PENDING = "Pending"
    CONFIRMED = "Confirmed"
    REJECTED = "Rejected"
    CANCELLED = "Cancelled"
    COMPLETED = "Completed"

class PaymentMethod(str, enum.Enum):
    CASH = "Cash"
    ONLINE = "Online"

class PaymentStatus(str, enum.Enum):
    PENDING =  "Pending"
    PAID = "Paid"
    FAILED = "Failed"
    REFUNDED = "Refunded"

# MODULE 1: USER

class User(Base):
    __tablename__ = "users"

    user_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    full_name = Column(String(120), nullable=False)
    email = Column(String(120), unique=True, index=True, nullable=False)
    phone_number = Column(String(20), nullable=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(Enum(UserRole), default=UserRole.PASSENGER, nullable=False)

    # UC01: Email verification fields
    is_verified = Column(Boolean, default=False, nullable=False)
    otp_code = Column(String(10), nullable=True)
    otp_expires_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    vehicle = relationship("Vehicle", back_populates="owner", uselist=False)
    documents = relationship("DriverDocument", back_populates="driver", uselist=False)

    driver_trips = relationship(
        "Trip",
        back_populates = "driver",
        foreign_keys = "Trip.driver_id"
    )

    passenger_bookings = relationship(
        "Booking",
        back_populates = "passenger",
        foreign_keys = "Booking.passenger_id"
    )

# MODULE 1: VEHICLE

class Vehicle(Base):
    __tablename__ = "vehicles"

    vehicle_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.user_id"), unique=True, nullable=False)
    car_model = Column(String(100), nullable=False)
    licence_plate = Column(String(20), unique=True, index=True, nullable=False)
    max_seats = Column(Integer, nullable=False)

    owner = relationship("User", back_populates="vehicle")

# MODULE 1: DRIVER DOCUMENT

class DriverDocument(Base):
    __tablename__ = "driver_documents"

    doc_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.user_id"), unique=True, nullable=False)
    driving_licence_path = Column(String(255), nullable=False)
    road_tax_path = Column(String(255), nullable=False)
    status = Column(Enum(VerificationStatus), default=VerificationStatus.PENDING, nullable=False)
    admin_remark = Column(Text, nullable=True)
    submitted_at = Column(DateTime, default=datetime.utcnow)
    reviewed_at = Column(DateTime, nullable=True)

    driver = relationship("User", back_populates="documents")

    # SHARED TRIP MODULE: MODULE 2 + MODULE 3

    class Trip(Base):
        __tablename__ = "trips"

        trip_id = Column(Integer, primary_key = Trues, index = True, autoincrement = True)
        driver_id = Column(Integer, ForeignKey("users.user_id"), nullable = False)

        origin = Column(String(255), nullable = False)
        destination = Column(String(255), nullable = False)

        # Coordinates support
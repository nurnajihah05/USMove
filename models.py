import enum
from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Enum, ForeignKey, Text, Float, Numeric, UniqueConstraint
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


class Vehicle(Base):
    __tablename__ = "vehicles"

    vehicle_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.user_id"), unique=True, nullable=False)
    car_model = Column(String(100), nullable=False)
    licence_plate = Column(String(20), unique=True, index=True, nullable=False)
    max_seats = Column(Integer, nullable=False)

    owner = relationship("User", back_populates="vehicle")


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


class TripStatus(str, enum.Enum):
    ACTIVE = "Active"
    ONGOING = "Ongoing"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class BookingStatus(str, enum.Enum):
    PENDING = "Pending"
    CONFIRMED = "Confirmed"
    REJECTED = "Rejected"
    CANCELLED = "Cancelled"
    COMPLETED = "Completed"


class PaymentStatus(str, enum.Enum):
    PENDING = "Pending"
    RECORDED ="Recorded"


# --- Module 4 needs: campus route table (DB01) ---
class CampusRoute(Base):
    __tablename__ = "campus_routes"
    __table_args__ = (UniqueConstraint("origin", "destination", name="uq_route_pair"),)

    route_id = Column(Integer, primary_key=True, autoincrement=True)
    origin = Column(String(120), nullable=False)
    destination = Column(String(120), nullable=False)
    distance_km = Column(Float, nullable=False)


# --- PLACEHOLDER shared with Module 2 (Trip Management).
class Trip(Base):
    __tablename__ = "trips"

    trip_id = Column(Integer, primary_key =True, index=True, autoincrement=True)
    driver_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    origin = Column(String(120), nullable=False)
    destination = Column(String(120), nullable=False)
    origin_lat = Column(Float, nullable=True)
    origin_lng = Column(Float, nullable=True)
    destination_lat = Column(Float, nullable=True)
    destination_lng = Column(Float, nullable= True)
    departure_datetime = Column(DateTime, nullable=False)
    total_seats = Column(Integer, nullable=False)
    total_fare = Column (Numeric(10, 2), nullable=False)
    status = Column (Enum(TripStatus), default=TripStatus.ACTIVE, nullable = False)

    bookings = relationship("Booking", back_populates="trip")


# --- PLACEHOLDER shared with Module 3 (Booking)
class Booking(Base):
    __tablename__ = "bookings"

    booking_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    trip_id = Column(Integer, ForeignKey("trips.trip_id"), nullable=False)
    passenger_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    seats_booked = Column(Integer, nullable=False)
    estimated_fare =Column(Numeric(10,2), nullable=False)   # fare for all seats in this booking
    finalized_fare = Column(Numeric(10,2), nullable=True)   # set when the fare is confirmed
    status = Column(Enum(BookingStatus), default=BookingStatus.PENDING, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    trip = relationship("Trip", back_populates="bookings")
    payments = relationship("Payment", back_populates="booking")


# --- PLACEHOLDER shared with Module 3 ---
class Payment(Base):
    __tablename__ = "payments"

    payment_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    booking_id = Column(Integer, ForeignKey("bookings.booking_id"), nullable=False)
    amount = Column(Numeric(10,2),nullable=False)
    method = Column(String(30), nullable=False) # Cash, Debit Card, E-Wallet, Online Banking
    status = Column(Enum(PaymentStatus), default=PaymentStatus.PENDING, nullable=False)
    recorded_at = Column(DateTime, nullable=True)


    booking = relationship("Booking", back_populates="payments")


















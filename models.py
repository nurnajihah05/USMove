import enum
from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Enum, ForeignKey, Text, Float, Numeric, CheckConstraint, UniqueConstraint
from sqlalchemy.orm import relationship
from database import Base

# MODULE 1: USER & VERIFICATION ENUMS

class UserRole(str, enum.Enum):
    PASSENGER = "Passenger"
    DRIVER = "Driver"
    ADMIN = "System Administrator"


class VerificationStatus(str, enum.Enum):
    NOT_SUBMITTED = "Not Submitted"
    PENDING = "Pending Review"
    APPROVED = "Approved"
    REJECTED = "Rejected"

# SHARED ENUMS: MODULE 2, 3, AND 4

class TripStatus(str, enum.Enum):
    ACTIVE = "Active"
    ONGOING = "Ongoing"
    CANCELLED = "Cancelled"
    COMPLETED = "Completed"

class BookingStatus(str, enum.Enum):
    PENDING = "Pending"
    CONFIRMED = "Confirmed"
    REJECTED = "Rejected"
    CANCELLED = "Cancelled"
    COMPLETED = "Completed"

class PaymentStatus(str, enum.Enum):
    PENDING =  "Pending"
    RECORDED = "Recorded"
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

    # (Najihah) UC01: Email verification fields
    is_verified = Column(Boolean, default=False, nullable=False)
    otp_code = Column(String(10), nullable=True)
    otp_expires_at = Column(DateTime, nullable=True)
    warning_count = Column(Integer, default=0, nullable=False)
    suspended_until = Column(DateTime, nullable=True)
    suspension_reason = Column(String(255), nullable=True)
    bank_name = Column(String(60), nullable=True)
    bank_account_number = Column(String(30), nullable=True)
    bank_account_holder = Column(String(120), nullable=True)
    duitnow_qr_path = Column(String(255), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    vehicle = relationship("Vehicle", back_populates="owner", uselist=False)
    documents = relationship("DriverDocument", back_populates="driver", uselist=False)
    reviews_received = relationship(
        "Review",
        foreign_keys="Review.driver_id",
        back_populates="driver",
    )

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

# --- Module 4 needs: campus route table (DB01) ---
class CampusRoute(Base):
    __tablename__ = "campus_routes"
    __table_args__ = (UniqueConstraint("origin", "destination", name="uq_route_pair"),)

    route_id = Column(Integer, primary_key=True, autoincrement=True)
    origin = Column(String(120), nullable=False)
    destination = Column(String(120), nullable=False)
    distance_km = Column(Float, nullable=False)

# SHARED TRIP MODEL: MODULE 2, 3, 4

class Trip(Base):
    __tablename__ = "trips"

    trip_id = Column(Integer, primary_key = True, index = True, autoincrement = True)
    driver_id = Column(Integer, ForeignKey("users.user_id"), nullable = False)

    origin = Column(String(255), nullable = False)
    destination = Column(String(255), nullable = False)

    # Coordinates for matchmaking and distance calculation
    origin_lat = Column(Float, nullable = True)
    origin_lng = Column(Float, nullable = True)

    destination_lat = Column(Float, nullable = True)
    destination_lng = Column(Float, nullable = True)

    departure_datetime = Column(DateTime, nullable = False)

    # Seat capacity management
    total_seats = Column(Integer, nullable = False)
    available_seats = Column(Integer, nullable = False)

    # Total trip fare
    total_fare = Column(Numeric(10, 2), nullable = False)

    arrived_at = Column(DateTime, nullable=True)

    status = Column(
        Enum(TripStatus),
        default = TripStatus.ACTIVE,
        nullable = False
    )

    created_at = Column(
         DateTime,
        default = datetime.utcnow
    )

    driver = relationship(
        "User",
        back_populates = "driver_trips",
        foreign_keys = [driver_id]
    )

    bookings = relationship(
        "Booking",
        back_populates = "trip"
    )

    driver_location = relationship(
        "DriverLocation",
        back_populates="trip",
        uselist=False,
        cascade="all, delete-orphan",
    )

    __table_args__ = (
         CheckConstraint(
            "total_seats > 0",
            name = "check_trip_total_seats"
        ),
        CheckConstraint(
            "available_seats >= 0 AND available_seats <= total_seats",
            name = "check_trip_available_seats"
        ),
        CheckConstraint(
            "total_fare >= 0",
            name = "check_trip_total_fare"
        ),
    )

# Current, consented driver location for a trip with confirmed bookings.
class DriverLocation(Base):
    __tablename__ = "driver_locations"

    location_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    trip_id = Column(Integer, ForeignKey("trips.trip_id"), unique=True, nullable=False)
    driver_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    accuracy_m = Column(Float, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    trip = relationship("Trip", back_populates="driver_location")
    driver = relationship("User")


class TripParticipantLocation(Base):
    __tablename__ = "trip_participant_locations"
    __table_args__ = (
        UniqueConstraint("trip_id", "user_id", name="uq_trip_participant_location"),
    )

    location_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    trip_id = Column(Integer, ForeignKey("trips.trip_id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    accuracy_m = Column(Float, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)


# BOOKING

class Booking(Base):
    __tablename__ = "bookings"

    booking_id = Column(
        Integer, primary_key = True, index = True, autoincrement = True
    )

    trip_id = Column(
        Integer, ForeignKey("trips.trip_id"), nullable=False
    )

    passenger_id = Column(
        Integer, ForeignKey("users.user_id"), nullable=False
    )
 
    # Number of seats requested by the passenger

    seats_booked = Column(Integer, nullable = False)

    estimated_fare = Column(Numeric(10,2), nullable = False)

    finalized_fare = Column(Numeric(10,2), nullable = True)

    status = Column(
        Enum(BookingStatus), default = BookingStatus.PENDING, nullable = False
    )

    created_at = Column(DateTime, default = datetime.utcnow)

    updated_at = Column(DateTime, default = datetime.utcnow, onupdate = datetime.utcnow)
    cancellation_requested_at = Column(DateTime, nullable=True)

    trip = relationship(
        "Trip",
        back_populates = "bookings"
    )

    passenger = relationship(
        "User",
        back_populates = "passenger_bookings",
        foreign_keys = [passenger_id]
    )

    payments = relationship(
        "Payment",
        back_populates = "booking"
    )

    @property
    def passenger_name(self):
        return self.passenger.full_name

    @property
    def driver_name(self):
        return self.trip.driver.full_name

    @property
    def trip_arrived_at(self):
        return self.trip.arrived_at

    __table_args__ = (
        CheckConstraint(
            "seats_booked > 0",
            name = "check_booking_seats"
        ),
        CheckConstraint(
            "estimated_fare >= 0",
            name ="check_booking_estimated_fare"
        ),
    )

# PAYMENT

class Payment(Base):
    __tablename__ = "payments"

    payment_id = Column(
        Integer,
        primary_key = True,
        index = True,
        autoincrement = True
    )

    booking_id = Column(
        Integer,
        ForeignKey("bookings.booking_id"),
        nullable = False
    )

    amount = Column(Numeric(10, 2), nullable = False)

    # Manual payment methods and Stripe card checkout

    method = Column(String(30), nullable = False)

    stripe_checkout_session_id = Column(String(255), nullable = True, unique = True)

    reference = Column(String(100), nullable = True)

    payment_type = Column(String(30), default="Fare", nullable=False)

    status = Column(
        Enum(PaymentStatus),
        default = PaymentStatus.PENDING,
        nullable = False
    )

    recorded_at = Column(DateTime, nullable = True)

    created_at = Column(DateTime, default = datetime.utcnow)

    booking = relationship("Booking", back_populates = "payments")

    __table_args__ = (
        CheckConstraint(
            "amount >= 0",
            name = "check_payment_amount"
        ),
    )


class Review(Base):
    __tablename__ = "trip_reviews"
    __table_args__ = (
        UniqueConstraint("booking_id", name="uq_trip_review_booking"),
        CheckConstraint("rating >= 1 AND rating <= 5", name="check_review_rating"),
    )

    review_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    booking_id = Column(Integer, ForeignKey("bookings.booking_id"), nullable=False)
    passenger_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    driver_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    rating = Column(Integer, nullable=False)
    comment = Column(Text, nullable=False)
    flagged_by_admin_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    flagged_at = Column(DateTime, nullable=True)
    flag_reason = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    booking = relationship("Booking", uselist=False)
    passenger = relationship("User", foreign_keys=[passenger_id])
    driver = relationship(
        "User",
        foreign_keys=[driver_id],
        back_populates="reviews_received",
    )
    flagged_by_admin = relationship("User", foreign_keys=[flagged_by_admin_id])











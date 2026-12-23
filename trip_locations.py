from datetime import datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from models import TripParticipantLocation


LOCATION_MAX_AGE = timedelta(seconds=90)


def save_participant_location(
    db: Session,
    trip_id: int,
    user_id: int,
    latitude: float,
    longitude: float,
    accuracy_m: float | None,
) -> TripParticipantLocation:
    location = (
        db.query(TripParticipantLocation)
        .filter(
            TripParticipantLocation.trip_id == trip_id,
            TripParticipantLocation.user_id == user_id,
        )
        .first()
    )
    if location is None:
        location = TripParticipantLocation(
            trip_id=trip_id,
            user_id=user_id,
            latitude=latitude,
            longitude=longitude,
            accuracy_m=accuracy_m,
        )
        db.add(location)
    else:
        location.latitude = latitude
        location.longitude = longitude
        location.accuracy_m = accuracy_m
        location.updated_at = datetime.utcnow()
    return location


def require_recent_participant_location(
    db: Session,
    trip_id: int,
    user_id: int,
) -> TripParticipantLocation:
    location = (
        db.query(TripParticipantLocation)
        .filter(
            TripParticipantLocation.trip_id == trip_id,
            TripParticipantLocation.user_id == user_id,
        )
        .first()
    )
    if location is None or datetime.utcnow() - location.updated_at > LOCATION_MAX_AGE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Location permission and a current location update are required for this active trip.",
        )
    return location

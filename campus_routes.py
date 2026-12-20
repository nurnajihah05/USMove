"""DB01: predefined campus routes with measured road distances.

The routes themselves live in campus_routes.csv (same folder), one per line:
    origin,destination,distance_km
    Desasiswa Bakti,USM Library,1.2

The app's place list (SUPPORTED_LOCATIONS) is built from the names used here.
A route works in both directions, so add each pair only once.
Pairs not listed fall back to a straight-line (haversine) estimate.
Bad lines are skipped with a warning; they never stop the app.
"""
import csv
from pathlib import Path

ROUTES_CSV = Path(__file__).resolve().parent / "campus_routes.csv"


def load_campus_routes(path: Path = ROUTES_CSV) -> list[tuple[str, str, float]]:
    if not path.exists():
        print(f"{path.name} not found: using straight-line distances only.")
        return []

    routes: list[tuple[str, str, float]] = []
    # utf-8-sig also reads files saved by Excel ("CSV UTF-8")
    with path.open(newline="", encoding="utf-8-sig") as f:
        for line_no, row in enumerate(csv.reader(f), start=1):
            if not row or not any(cell.strip() for cell in row):
                continue  # blank line
            if line_no == 1 and row[0].strip().lower() == "origin":
                continue  # header
            if len(row) < 3:
                print(f"{path.name} line {line_no}: needs origin,destination,distance_km. Skipped: {row}")
                continue
            origin, destination, km_text = (cell.strip() for cell in row[:3])
            try:
                km = float(km_text)
            except ValueError:
                print(f"{path.name} line {line_no}: '{km_text}' is not a number. Skipped.")
                continue
            if km <= 0 or not origin or not destination or origin == destination:
                print(f"{path.name} line {line_no}: invalid route. Skipped: {row}")
                continue
            routes.append((origin, destination, km))
    return routes


DEFAULT_CAMPUS_ROUTES: list[tuple[str, str, float]] = load_campus_routes()


def route_distance_km(origin: str, destination: str) -> float | None:
    """Measured distance between two places, in either direction, or None if not listed."""
    for route_origin, route_destination, km in DEFAULT_CAMPUS_ROUTES:
        if {route_origin, route_destination} == {origin, destination} and origin != destination:
            return float(km)
    return None


def campus_location_names() -> list[str]:
    """Every place named in campus_routes.csv, A-Z, each once. Used for SUPPORTED_LOCATIONS."""
    names = {name for origin, destination, _ in DEFAULT_CAMPUS_ROUTES for name in (origin, destination)}
    return sorted(names, key=str.lower)

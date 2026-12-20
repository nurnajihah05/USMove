import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from database import Base, SessionLocal, engine
from models import User, UserRole
from module1_auth_profile import promote_pending_driver_applicants, router as module1_router
from security import hash_password
from module2_trip import router as module2_router
from module3_booking import router as module3_router
from module4_dashboard import router as module4_router, seed_campus_routes

# Create database tables automatically if they do not exist yet
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="USMove API - Campus Carpooling System",
    description="Backend API for USMove (CAT304 Group 17)",
    version="1.0.0",
)

# Enable CORS so frontend clients can communicate with FastAPI
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve the mobile-first Frontend Web App (driver uploads stay private behind RBAC)
os.makedirs("frontend", exist_ok=True)
app.mount("/app", StaticFiles(directory="frontend", html=True), name="frontend")

# Register Module 1 router (and future Module 2, 3, 4 routers)
app.include_router(module1_router)
app.include_router(module2_router)
app.include_router(module3_router)
app.include_router(module4_router)


@app.on_event("startup")
def seed_default_admin():
    db = SessionLocal()
    try:
        admin_email = "admin@student.usm.my"
        existing_admin = db.query(User).filter(User.email == admin_email).first()
        if not existing_admin:
            admin = User(
                full_name="USMove System Admin",
                email=admin_email,
                password_hash=hash_password("Admin1234"),
                role=UserRole.ADMIN,
                is_verified=True,
            )
            db.add(admin)
            db.commit()
    finally:
        db.close()

@app.on_event("startup")
def seed_routes_on_startup():
    db = SessionLocal()
    try:
        seed_campus_routes(db)
    finally:
        db.close()


@app.on_event("startup")
def promote_existing_driver_applicants():
    db = SessionLocal()
    try:
        promote_pending_driver_applicants(db)
    finally:
        db.close()


@app.get("/")
def health_check():
    return {"status": "online", "project": "USMove", "app_url": "http://127.0.0.1:8000/app"}


@app.get("/api/config/maps")
def google_maps_configuration():
    return {"google_maps_api_key": os.getenv("GOOGLE_MAPS_API_KEY", "")}


if __name__ == "__main__":
    import threading
    import webbrowser
    import uvicorn

    threading.Timer(1.5, lambda: webbrowser.open("http://127.0.0.1:8000/app")).start()
    print("Open the app: http://127.0.0.1:8000/app")
    uvicorn.run(app, host="0.0.0.0", port=8000)

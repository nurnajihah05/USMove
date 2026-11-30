from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# Update user, password, host, and database name to match your local/shared MySQL setup
DATABASE_URL = "sqlite:///./usmove.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
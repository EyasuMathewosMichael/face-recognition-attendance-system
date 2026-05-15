import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
FACE_IMAGES_DIR = DATA_DIR / "face_images"
ENCODINGS_DIR = DATA_DIR / "encodings"
EXPORTS_DIR = BASE_DIR / "exports"

# PostgreSQL connection — set these via environment variables or a .env file.
# Example: set DB_HOST=192.168.1.10 before running the app.
DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = int(os.environ.get("DB_PORT", "5432"))
DB_NAME = os.environ.get("DB_NAME", "attendance")
DB_USER = os.environ.get("DB_USER", "postgres")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "")

DATE_FORMAT = "%Y-%m-%d"
TIME_FORMAT = "%H:%M:%S"

DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "admin123"
DEFAULT_INSTRUCTOR_PASSWORD = "teach123"
DEFAULT_CAMERA_INDEX = 0
DEFAULT_CAMERA_SCAN_LIMIT = 5
DEFAULT_SMTP_PORT = 587

DEFAULT_SETTINGS = {
    "smtp_host": "",
    "smtp_port": str(DEFAULT_SMTP_PORT),
    "smtp_username": "",
    "smtp_password": "",
    "email_sender": "",
    "email_recipients": "",
    "auto_email_reports": "0",
    "default_camera_index": str(DEFAULT_CAMERA_INDEX),
    "enable_mask_detection": "0",
    "face_recognition_tolerance": "0.4",
}


def ensure_directories() -> None:
    for directory in (DATA_DIR, FACE_IMAGES_DIR, ENCODINGS_DIR, EXPORTS_DIR):
        directory.mkdir(parents=True, exist_ok=True)

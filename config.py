from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
FACE_IMAGES_DIR = DATA_DIR / "face_images"
ENCODINGS_DIR = DATA_DIR / "encodings"
EXPORTS_DIR = BASE_DIR / "exports"
DB_PATH = DATA_DIR / "attendance.db"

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

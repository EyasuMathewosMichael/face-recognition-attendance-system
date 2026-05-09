from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
FACE_IMAGES_DIR = DATA_DIR / "face_images"
ENCODINGS_DIR = DATA_DIR / "encodings"
EXPORTS_DIR = BASE_DIR / "exports"
DB_PATH = DATA_DIR / "attendance.db"

DATE_FORMAT = "%Y-%m-%d"
TIME_FORMAT = "%H:%M:%S"


def ensure_directories() -> None:
    for directory in (DATA_DIR, FACE_IMAGES_DIR, ENCODINGS_DIR, EXPORTS_DIR):
        directory.mkdir(parents=True, exist_ok=True)

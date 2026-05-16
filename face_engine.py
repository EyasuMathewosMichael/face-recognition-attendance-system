from pathlib import Path
import sys
import warnings

try:
    import cv2
except ImportError:  # pragma: no cover - environment dependent
    cv2 = None

try:
    warnings.filterwarnings(
        "ignore",
        message="pkg_resources is deprecated as an API.*",
        category=UserWarning,
    )
    import face_recognition
except ImportError:  # pragma: no cover - environment dependent
    face_recognition = None

try:
    import numpy as np
except ImportError:  # pragma: no cover - environment dependent
    np = None

from config import DEFAULT_CAMERA_SCAN_LIMIT
from models import CameraDevice, RecognitionResult, Student


class DependencyUnavailableError(RuntimeError):
    """Raised when required computer-vision libraries are not installed."""


def _cascade_path(filename: str) -> str:
    """Resolve a Haar cascade XML path that works both from source and PyInstaller exe."""
    # When frozen by PyInstaller, data files land in sys._MEIPASS
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS) / "cv2" / "data"
        candidate = base / filename
        if candidate.exists():
            return str(candidate)
        # Fallback: search recursively under _MEIPASS
        for found in Path(sys._MEIPASS).rglob(filename):
            return str(found)
    # Running from source — use cv2's own data directory
    if cv2 is not None:
        return str(Path(cv2.data.haarcascades) / filename)
    return filename


class FaceEngine:
    def __init__(self):
        self.smile_detector = None
        if cv2 is not None:
            smile_path = _cascade_path("haarcascade_smile.xml")
            self.smile_detector = cv2.CascadeClassifier(smile_path)

    def ensure_available(self) -> None:
        missing = []
        if cv2 is None:
            missing.append("opencv-python")
        if face_recognition is None:
            missing.append("face-recognition")
        if np is None:
            missing.append("numpy")

        if missing:
            raise DependencyUnavailableError(
                "Missing required dependencies: "
                + ", ".join(missing)
                + ". Install them with `setup_windows.bat` on Windows."
            )

    def _open_camera(self, camera_index: int):
        if cv2 is None:
            raise DependencyUnavailableError("OpenCV is required to access cameras.")

        if hasattr(cv2, "CAP_DSHOW"):
            camera = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
            if camera.isOpened():
                return camera
            camera.release()

        return cv2.VideoCapture(camera_index)

    def list_available_cameras(
        self, max_devices: int = DEFAULT_CAMERA_SCAN_LIMIT
    ) -> list[CameraDevice]:
        if cv2 is None:
            return []

        cameras: list[CameraDevice] = []
        for index in range(max_devices):
            camera = self._open_camera(index)
            try:
                if not camera.isOpened():
                    continue
                success, _ = camera.read()
                if success:
                    cameras.append(CameraDevice(index=index, label=f"Camera {index}"))
            finally:
                camera.release()

        return cameras

    def _prepare_rgb_image(self, image, source: str) -> "np.ndarray":
        self.ensure_available()

        rgb_image = np.asarray(image)
        if rgb_image.ndim == 2:
            rgb_image = np.stack((rgb_image, rgb_image, rgb_image), axis=-1)
        elif rgb_image.ndim == 3 and rgb_image.shape[2] == 4:
            rgb_image = rgb_image[:, :, :3]
        elif rgb_image.ndim != 3 or rgb_image.shape[2] != 3:
            raise RuntimeError(
                f"{source} must be an RGB image with exactly 3 color channels."
            )

        if rgb_image.dtype != np.uint8:
            rgb_image = rgb_image.astype(np.uint8)

        return np.ascontiguousarray(rgb_image)

    def capture_face_image(
        self, destination: Path, camera_index: int = 0
    ) -> Path | None:
        if cv2 is None:
            raise DependencyUnavailableError(
                "OpenCV is required to capture webcam images."
            )

        detector = cv2.CascadeClassifier(
            _cascade_path("haarcascade_frontalface_default.xml")
        )
        if detector.empty():
            raise RuntimeError(
                "Face detection model not found. "
                "Ensure haarcascade_frontalface_default.xml is bundled with the application."
            )
        camera = self._open_camera(camera_index)
        if not camera.isOpened():
            raise RuntimeError(f"Could not access camera {camera_index}.")

        destination.parent.mkdir(parents=True, exist_ok=True)

        try:
            while True:
                success, frame = camera.read()
                if not success:
                    raise RuntimeError("Failed to read a frame from the webcam.")

                grayscale = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                faces = detector.detectMultiScale(
                    grayscale,
                    scaleFactor=1.2,
                    minNeighbors=5,
                    minSize=(120, 120),
                )

                preview = frame.copy()
                for x, y, width, height in faces:
                    cv2.rectangle(
                        preview,
                        (x, y),
                        (x + width, y + height),
                        (0, 255, 0),
                        2,
                    )

                cv2.putText(
                    preview,
                    f"Camera {camera_index} | SPACE to capture | Q to cancel",
                    (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 255),
                    2,
                )
                cv2.imshow("Register Student", preview)

                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    return None
                if key == 32:
                    if len(faces) != 1:
                        raise RuntimeError(
                            "Capture requires exactly one visible face in the frame."
                        )
                    cv2.imwrite(str(destination), frame)
                    return destination
        finally:
            camera.release()
            cv2.destroyAllWindows()

    def encode_image(self, image_path: Path):
        self.ensure_available()

        image = self._prepare_rgb_image(
            face_recognition.load_image_file(str(image_path)),
            source="The captured image",
        )
        locations = face_recognition.face_locations(image)

        if len(locations) != 1:
            raise RuntimeError(
                "The captured image must contain exactly one clear face."
            )

        encodings = face_recognition.face_encodings(image, known_face_locations=locations)
        if not encodings:
            raise RuntimeError("No face encoding could be generated from the image.")

        return encodings[0]

    def save_encoding(self, destination: Path, encoding) -> None:
        self.ensure_available()
        destination.parent.mkdir(parents=True, exist_ok=True)
        np.save(destination, encoding)

    def load_encoding(self, encoding_path: Path):
        self.ensure_available()
        return np.load(encoding_path, allow_pickle=False)

    def _detect_mask_status(self, frame, bounds: tuple[int, int, int, int]) -> str:
        if cv2 is None or self.smile_detector is None or self.smile_detector.empty():
            return "Mask check unavailable"

        top, right, bottom, left = bounds
        left = max(left, 0)
        top = max(top, 0)
        right = min(right, frame.shape[1])
        bottom = min(bottom, frame.shape[0])

        face_region = frame[top:bottom, left:right]
        if face_region.size == 0:
            return "Mask check unavailable"

        lower_half = face_region[face_region.shape[0] // 2 :, :]
        if lower_half.size == 0:
            return "Mask check unavailable"

        grayscale = cv2.cvtColor(lower_half, cv2.COLOR_BGR2GRAY)
        smiles = self.smile_detector.detectMultiScale(
            grayscale,
            scaleFactor=1.7,
            minNeighbors=20,
            minSize=(25, 25),
        )
        if len(smiles) > 0:
            return "No mask detected"
        return "Mask likely on"

    def identify_faces_from_webcam(
        self,
        known_students: list[tuple[Student, object]],
        tolerance: float = 0.5,
        camera_index: int = 0,
        enable_mask_detection: bool = False,
    ) -> list[RecognitionResult]:
        self.ensure_available()

        if not known_students:
            return []

        camera = self._open_camera(camera_index)
        if not camera.isOpened():
            raise RuntimeError(f"Could not access camera {camera_index}.")

        known_encodings = [encoding for _, encoding in known_students]
        recognized_students: dict[int, RecognitionResult] = {}
        process_every_other_frame = True
        label_data: list[tuple[tuple[int, int, int, int], str, str]] = []

        try:
            while True:
                success, frame = camera.read()
                if not success:
                    raise RuntimeError("Failed to read a frame from the webcam.")

                process_every_other_frame = not process_every_other_frame

                if process_every_other_frame:
                    label_data = []
                    small_frame = cv2.resize(frame, (0, 0), fx=0.25, fy=0.25)
                    rgb_small_frame = self._prepare_rgb_image(
                        cv2.cvtColor(small_frame, cv2.COLOR_BGR2RGB),
                        source="The webcam frame",
                    )

                    locations = face_recognition.face_locations(rgb_small_frame)
                    encodings = face_recognition.face_encodings(
                        rgb_small_frame, known_face_locations=locations
                    )

                    for face_encoding, location in zip(encodings, locations):
                        distances = face_recognition.face_distance(
                            known_encodings, face_encoding
                        )
                        best_match_index = int(np.argmin(distances))
                        name = "Unknown"
                        mask_status = (
                            "Mask check disabled"
                            if not enable_mask_detection
                            else "Mask check unavailable"
                        )

                        top, right, bottom, left = location
                        scaled_bounds = (top * 4, right * 4, bottom * 4, left * 4)

                        if distances[best_match_index] <= tolerance:
                            student = known_students[best_match_index][0]
                            if enable_mask_detection:
                                mask_status = self._detect_mask_status(frame, scaled_bounds)
                            name = student.full_name
                            recognized_students[student.id] = RecognitionResult(
                                student=student,
                                mask_status=mask_status,
                            )

                        label_data.append((scaled_bounds, name, mask_status))

                for (top, right, bottom, left), name, mask_status in label_data:
                    cv2.rectangle(frame, (left, top), (right, bottom), (0, 255, 0), 2)
                    cv2.rectangle(
                        frame,
                        (left, bottom - 44),
                        (right, bottom),
                        (0, 255, 0),
                        cv2.FILLED,
                    )
                    cv2.putText(
                        frame,
                        name,
                        (left + 6, bottom - 24),
                        cv2.FONT_HERSHEY_DUPLEX,
                        0.55,
                        (0, 0, 0),
                        1,
                    )
                    cv2.putText(
                        frame,
                        mask_status,
                        (left + 6, bottom - 8),
                        cv2.FONT_HERSHEY_DUPLEX,
                        0.45,
                        (0, 0, 0),
                        1,
                    )

                cv2.putText(
                    frame,
                    f"Camera {camera_index} | Press Q to finish attendance capture",
                    (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    (0, 255, 255),
                    2,
                )
                cv2.imshow("Attendance Scanner", frame)

                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    break
        finally:
            camera.release()
            cv2.destroyAllWindows()

        return list(recognized_students.values())

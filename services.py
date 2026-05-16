import csv
from datetime import date, datetime
from email.message import EmailMessage
from pathlib import Path
import re
import smtplib

from config import (
    DATE_FORMAT,
    DEFAULT_INSTRUCTOR_PASSWORD,
    ENCODINGS_DIR,
    EXPORTS_DIR,
    FACE_IMAGES_DIR,
)
from database import DatabaseManager
from face_engine import FaceEngine
from models import (
    AppSettings,
    AttendanceOutcome,
    CameraDevice,
    Course,
    DailySummary,
    DashboardStats,
    Enrollment,
    Instructor,
    Student,
    UserSession,
)
from security import hash_password, verify_password


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip())
    return cleaned.strip("_").lower() or "item"


class AttendanceService:
    def __init__(self, database: DatabaseManager, face_engine: FaceEngine):
        self.database = database
        self.face_engine = face_engine

    def authenticate_admin(self, username: str, password: str) -> UserSession | None:
        username = username.strip()
        stored_password_hash = self.database.get_admin_password_hash(username)
        if not stored_password_hash or not verify_password(password, stored_password_hash):
            return None
        return UserSession(
            role="admin",
            user_id=None,
            display_name=username,
            email="",
        )

    def authenticate_instructor(self, email: str, password: str) -> UserSession | None:
        email = email.strip().lower()
        auth_row = self.database.get_instructor_password_hash(email)
        if not auth_row:
            return None

        instructor_id, password_hash_value = auth_row
        if not verify_password(password, password_hash_value):
            return None

        instructor = self.database.get_instructor_by_email(email)
        if instructor is None:
            return None

        return UserSession(
            role="instructor",
            user_id=instructor_id,
            display_name=instructor.full_name,
            email=instructor.email,
        )

    def change_admin_password(
        self, username: str, current_password: str, new_password: str
    ) -> None:
        current_session = self.authenticate_admin(username, current_password)
        if current_session is None:
            raise ValueError("The current admin password is incorrect.")
        if len(new_password.strip()) < 6:
            raise ValueError("The new password must contain at least 6 characters.")

        self.database.update_admin_password(
            username.strip(), hash_password(new_password.strip())
        )

    def change_instructor_password(
        self, instructor_id: int, email: str, current_password: str, new_password: str
    ) -> None:
        session = self.authenticate_instructor(email, current_password)
        if session is None or session.user_id != instructor_id:
            raise ValueError("The current instructor password is incorrect.")
        if len(new_password.strip()) < 6:
            raise ValueError("The new password must contain at least 6 characters.")
        self.database.update_instructor_password(
            instructor_id, hash_password(new_password.strip())
        )

    def get_app_settings(self) -> AppSettings:
        return self.database.get_app_settings()

    def save_app_settings(
        self,
        smtp_host: str,
        smtp_port: str,
        smtp_username: str,
        smtp_password: str,
        email_sender: str,
        email_recipients: str,
        auto_email_reports: bool,
        default_camera_index: int,
        enable_mask_detection: bool,
        face_recognition_tolerance: str,
    ) -> AppSettings:
        smtp_port_value = smtp_port.strip() or "587"
        if not smtp_port_value.isdigit():
            raise ValueError("SMTP port must be a whole number.")

        payload = {
            "smtp_host": smtp_host.strip(),
            "smtp_port": smtp_port_value,
            "smtp_username": smtp_username.strip(),
            "smtp_password": smtp_password,
            "email_sender": email_sender.strip(),
            "email_recipients": email_recipients.strip(),
            "auto_email_reports": "1" if auto_email_reports else "0",
            "default_camera_index": str(default_camera_index),
            "enable_mask_detection": "1" if enable_mask_detection else "0",
            "face_recognition_tolerance": face_recognition_tolerance.strip(),
        }
        self.database.save_app_settings(payload)
        return self.database.get_app_settings()

    def get_dashboard_stats(self, instructor_id: int | None = None) -> DashboardStats:
        return self.database.get_dashboard_stats(instructor_id)

    def list_available_cameras(self) -> list[CameraDevice]:
        return self.face_engine.list_available_cameras()

    def register_student(
        self,
        student_code: str,
        full_name: str,
        department: str,
        email: str = "",
        camera_index: int | None = None,
    ) -> Student:
        settings = self.get_app_settings()
        selected_camera = (
            settings.default_camera_index if camera_index is None else int(camera_index)
        )
        student_code = student_code.strip().upper()
        full_name = full_name.strip()
        department = department.strip()
        email = email.strip().lower()

        if not student_code or not full_name or not department:
            raise ValueError("Student ID, full name, and department are required.")
        if email and "@" not in email:
            raise ValueError("Student email must contain '@' or be left blank.")
        if self.database.get_student_by_code(student_code):
            raise ValueError(f"Student ID '{student_code}' is already registered.")

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = slugify(f"{student_code}_{full_name}")
        image_path = FACE_IMAGES_DIR / f"{safe_name}_{timestamp}.jpg"
        encoding_path = ENCODINGS_DIR / f"{safe_name}_{timestamp}.npy"

        captured_image = self.face_engine.capture_face_image(
            image_path, camera_index=selected_camera
        )
        if captured_image is None:
            raise RuntimeError("Student registration was cancelled before capture.")

        try:
            encoding = self.face_engine.encode_image(captured_image)

            # ── duplicate face check ──────────────────────────────────
            existing_students = self.database.list_students()
            for existing in existing_students:
                existing_enc_path = Path(existing.encoding_path)
                if not existing_enc_path.exists():
                    continue
                existing_enc = self.face_engine.load_encoding(existing_enc_path)
                tolerance = float(self.get_app_settings().face_recognition_tolerance)
                import numpy as _np
                distance = _np.linalg.norm(encoding - existing_enc)
                if distance <= tolerance:
                    image_path.unlink(missing_ok=True)
                    raise ValueError(
                        f"This face is already registered under student "
                        f"'{existing.full_name}' (ID: {existing.student_code}). "
                        f"Each student can only be registered once."
                    )
            # ─────────────────────────────────────────────────────────

            self.face_engine.save_encoding(encoding_path, encoding)
            return self.database.add_student(
                student_code=student_code,
                full_name=full_name,
                department=department,
                email=email,
                image_path=str(image_path),
                encoding_path=str(encoding_path),
            )
        except Exception:
            image_path.unlink(missing_ok=True)
            encoding_path.unlink(missing_ok=True)
            raise

    def list_students(self) -> list[Student]:
        return self.database.list_students()

    def get_student(self, student_id: int) -> Student | None:
        return self.database.get_student(student_id)

    def update_student(
        self,
        student_id: int,
        student_code: str,
        full_name: str,
        department: str,
        email: str,
    ) -> Student:
        student_code = student_code.strip().upper()
        full_name = full_name.strip()
        department = department.strip()
        email = email.strip()

        if not student_code or not full_name:
            raise ValueError("Student ID and name are required.")
        if email and "@" not in email:
            raise ValueError("Student email must contain '@' or be blank.")
        existing = self.database.get_student_by_code(student_code)
        if existing and existing.id != student_id:
            raise ValueError(f"Student ID '{student_code}' is already registered.")

        return self.database.update_student(student_id, student_code, full_name, department, email)

    def delete_student(self, student_id: int) -> None:
        self.database.delete_student(student_id)

    def restore_student(self, student_id: int) -> None:
        self.database.restore_student(student_id)

    def create_instructor(
        self,
        full_name: str,
        email: str,
        department: str,
        password: str = DEFAULT_INSTRUCTOR_PASSWORD,
    ) -> Instructor:
        full_name = full_name.strip()
        email = email.strip().lower()
        department = department.strip()
        password = password.strip() or DEFAULT_INSTRUCTOR_PASSWORD

        if not full_name or not email or not department:
            raise ValueError("Instructor name, email, and department are required.")
        if "@" not in email:
            raise ValueError("Instructor email must contain '@'.")
        if self.database.get_instructor_by_email(email):
            raise ValueError(f"Instructor email '{email}' is already registered.")
        if len(password) < 6:
            raise ValueError("Instructor password must contain at least 6 characters.")

        return self.database.add_instructor(
            full_name=full_name,
            email=email,
            department=department,
            password_hash=hash_password(password),
        )

    def list_instructors(self) -> list[Instructor]:
        return self.database.list_instructors()

    def get_instructor(self, instructor_id: int) -> Instructor | None:
        return self.database.get_instructor(instructor_id)

    def update_instructor(
        self,
        instructor_id: int,
        full_name: str,
        email: str,
        department: str,
    ) -> Instructor:
        full_name = full_name.strip()
        email = email.strip().lower()
        department = department.strip()

        if not full_name or not email:
            raise ValueError("Instructor name and email are required.")
        if "@" not in email:
            raise ValueError("Instructor email must contain '@'.")
        existing = self.database.get_instructor_by_email(email)
        if existing and existing.id != instructor_id:
            raise ValueError(f"Instructor email '{email}' is already registered.")

        return self.database.update_instructor(instructor_id, full_name, email, department)

    def delete_instructor(self, instructor_id: int) -> None:
        self.database.delete_instructor(instructor_id)

    def restore_instructor(self, instructor_id: int) -> None:
        self.database.restore_instructor(instructor_id)

    def get_instructor_by_email(self, email: str) -> Instructor | None:
        return self.database.get_instructor_by_email(email.strip().lower())

    def create_course(
        self,
        course_code: str,
        course_name: str,
        instructor_id: int,
        description: str = "",
    ) -> Course:
        course_code = course_code.strip().upper()
        course_name = course_name.strip()
        description = description.strip()

        if not course_code or not course_name:
            raise ValueError("Course code and course name are required.")
        if instructor_id <= 0:
            raise ValueError("A valid instructor must be selected.")

        return self.database.add_course(
            course_code=course_code,
            course_name=course_name,
            instructor_id=instructor_id,
            description=description,
        )

    def get_course(self, course_id: int) -> Course | None:
        return self.database.get_course(course_id)

    def list_courses(self, instructor_id: int | None = None) -> list[Course]:
        return self.database.list_courses(instructor_id)

    def update_course(
        self,
        course_id: int,
        course_code: str,
        course_name: str,
        instructor_id: int,
        description: str,
    ) -> Course:
        course_code = course_code.strip().upper()
        course_name = course_name.strip()
        description = description.strip()

        if not course_code or not course_name:
            raise ValueError("Course code and name are required.")
        if instructor_id <= 0:
            raise ValueError("A valid instructor must be selected.")

        return self.database.update_course(course_id, course_code, course_name, instructor_id, description)

    def delete_course(self, course_id: int) -> None:
        self.database.delete_course(course_id)

    def restore_course(self, course_id: int) -> None:
        self.database.restore_course(course_id)

    def enroll_student(self, student_code: str, course_id: int) -> Enrollment:
        student_code = student_code.strip().upper()
        if not student_code:
            raise ValueError("A valid student must be selected.")
        if course_id <= 0:
            raise ValueError("A valid course must be selected.")

        student = self.database.get_student_by_code(student_code)
        if student is None:
            raise ValueError(f"Student ID '{student_code}' was not found.")

        course = self.database.get_course(course_id)
        if course is None:
            raise ValueError("The selected course was not found.")

        return self.database.enroll_student(student.id, course_id)

    def delete_enrollment(self, enrollment_id: int) -> None:
        self.database.delete_enrollment(enrollment_id)

    def restore_enrollment(self, enrollment_id: int) -> None:
        self.database.restore_enrollment(enrollment_id)

    def list_enrollments(
        self, course_id: int | None = None, instructor_id: int | None = None
    ) -> list[Enrollment]:
        return self.database.list_enrollments(course_id, instructor_id)

    def list_students_by_course(self, course_id: int) -> list[Student]:
        return self.database.list_students_by_course(course_id)

    def mark_course_attendance(
        self,
        course_id: int,
        instructor_id: int,
        attendance_date: date | None = None,
        camera_index: int | None = None,
        enable_mask_detection: bool | None = None,
    ) -> list[AttendanceOutcome]:
        course = self.database.get_course(course_id)
        if course is None:
            raise RuntimeError("Select a valid course before starting attendance.")
        if course.instructor_id != instructor_id:
            raise RuntimeError("Only the assigned instructor can run attendance for this course.")

        enrolled_students = self.database.list_students_by_course(course_id)
        if not enrolled_students:
            raise RuntimeError("No students are enrolled in this course yet.")

        settings = self.get_app_settings()
        selected_camera = (
            settings.default_camera_index if camera_index is None else int(camera_index)
        )
        mask_detection_enabled = (
            settings.enable_mask_detection
            if enable_mask_detection is None
            else bool(enable_mask_detection)
        )
        face_recognition_tolerance = float(settings.face_recognition_tolerance)

        known_students: list[tuple[Student, object]] = []
        for student in enrolled_students:
            encoding_path = Path(student.encoding_path)
            if encoding_path.exists():
                known_students.append(
                    (student, self.face_engine.load_encoding(encoding_path))
                )

        if not known_students:
            raise RuntimeError(
                "No valid face encodings were found for students enrolled in this course."
            )

        recognized_students = self.face_engine.identify_faces_from_webcam(
            known_students,
            tolerance=face_recognition_tolerance,
            camera_index=selected_camera,
            enable_mask_detection=mask_detection_enabled,
        )

        results: list[AttendanceOutcome] = []
        for recognition in recognized_students:
            created = self.database.mark_attendance(
                recognition.student.id,
                course_id,
                instructor_id,
                attendance_date,
            )
            results.append(
                AttendanceOutcome(
                    student=recognition.student,
                    course=course,
                    created=created,
                    mask_status=recognition.mask_status,
                )
            )
        return results

    def get_attendance_records(
        self,
        attendance_date: str | None = None,
        course_id: int | None = None,
        instructor_id: int | None = None,
    ):
        return self.database.get_attendance_records(attendance_date, course_id, instructor_id)

    def delete_attendance_record(self, record_id: int) -> None:
        self.database.delete_attendance_record(record_id)

    def get_daily_summary(
        self,
        attendance_date: str | None = None,
        course_id: int | None = None,
        instructor_id: int | None = None,
    ) -> DailySummary:
        date_value = attendance_date or date.today().strftime(DATE_FORMAT)
        return self.database.get_daily_summary(date_value, course_id, instructor_id)

    def export_attendance_csv(
        self,
        destination: Path,
        attendance_date: str | None = None,
        course_id: int | None = None,
        instructor_id: int | None = None,
    ) -> Path:
        records = self.get_attendance_records(attendance_date, course_id, instructor_id)
        destination.parent.mkdir(parents=True, exist_ok=True)

        with destination.open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(
                [
                    "Student ID",
                    "Student Name",
                    "Course Code",
                    "Course Name",
                    "Instructor",
                    "Attendance Date",
                    "Check-in Time",
                    "Status",
                ]
            )
            for record in records:
                writer.writerow(
                    [
                        record.student_code,
                        record.full_name,
                        record.course_code,
                        record.course_name,
                        record.instructor_name,
                        record.attendance_date,
                        record.check_in_time,
                        record.status,
                    ]
                )

        return destination

    def default_export_path(
        self, attendance_date: str | None = None, course: Course | None = None
    ) -> Path:
        attendance_date = attendance_date or date.today().strftime(DATE_FORMAT)
        suffix = slugify(course.course_code) if course else "all_courses"
        return EXPORTS_DIR / f"attendance_{suffix}_{attendance_date}.csv"

    def send_attendance_report_email(
        self,
        attendance_date: str | None = None,
        course_id: int | None = None,
        instructor_id: int | None = None,
    ) -> list[str]:
        settings = self.get_app_settings()
        
        # Determine recipients based on instructor_id
        if instructor_id is not None:
            instructor = self.database.get_instructor(instructor_id)
            if instructor is None:
                raise RuntimeError(f"Instructor with ID {instructor_id} not found.")
            recipients = [instructor.email]
        else:
            recipients = self._parse_recipients(settings.email_recipients)
        
        if not settings.smtp_host or not settings.email_sender or not recipients:
            raise RuntimeError(
                "SMTP host, sender email, and at least one recipient are required."
            )

        summary = self.get_daily_summary(attendance_date, course_id, instructor_id)
        subject_scope = "All Courses"
        if course_id is not None:
            course = self.database.get_course(course_id)
            if course:
                subject_scope = f"{course.course_code} - {course.course_name}"

        message = EmailMessage()
        message["Subject"] = f"Attendance Report - {subject_scope} - {summary.attendance_date}"
        message["From"] = settings.email_sender
        message["To"] = ", ".join(recipients)
        message.set_content(self._build_attendance_email_body(summary))

        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
            server.ehlo()
            if settings.smtp_port in (587, 2525):
                server.starttls()
                server.ehlo()
            if settings.smtp_username and settings.smtp_password:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(message)

        return recipients

    def _build_attendance_email_body(self, summary: DailySummary) -> str:
        present_lines = [
            (
                f"- {record.full_name} ({record.student_code}) | "
                f"{record.course_code} | {record.check_in_time}"
            )
            for record in summary.records
        ] or ["- No students marked present"]

        absent_lines = [
            f"- {student.full_name} ({student.student_code})"
            for student in summary.absentees
        ] or ["- No absentees"]

        return "\n".join(
            [
                f"Attendance Date: {summary.attendance_date}",
                f"Total Students in Scope: {summary.total_students}",
                f"Present: {summary.present_count}",
                f"Absent: {summary.absent_count}",
                "",
                "Present Students:",
                *present_lines,
                "",
                "Absent Students:",
                *absent_lines,
            ]
        )

    @staticmethod
    def _parse_recipients(email_recipients: str) -> list[str]:
        return [value.strip() for value in email_recipients.split(",") if value.strip()]

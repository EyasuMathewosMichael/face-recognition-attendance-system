from dataclasses import dataclass


@dataclass(slots=True)
class Student:
    id: int
    student_code: str
    full_name: str
    department: str
    email: str
    image_path: str
    encoding_path: str
    created_at: str


@dataclass(slots=True)
class Instructor:
    id: int
    full_name: str
    email: str
    department: str
    created_at: str


@dataclass(slots=True)
class Course:
    id: int
    course_code: str
    course_name: str
    instructor_id: int
    instructor_name: str
    description: str
    created_at: str


@dataclass(slots=True)
class Enrollment:
    id: int
    student_id: int
    course_id: int
    student_code: str
    full_name: str
    course_code: str
    course_name: str
    enrolled_at: str


@dataclass(slots=True)
class AttendanceRecord:
    id: int
    student_id: int
    course_id: int
    instructor_id: int
    student_code: str
    full_name: str
    course_code: str
    course_name: str
    instructor_name: str
    attendance_date: str
    check_in_time: str
    status: str


@dataclass(slots=True)
class AttendanceOutcome:
    student: Student
    course: Course
    created: bool
    mask_status: str


@dataclass(slots=True)
class RecognitionResult:
    student: Student
    mask_status: str


@dataclass(slots=True)
class AppSettings:
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    email_sender: str
    email_recipients: str
    auto_email_reports: bool
    default_camera_index: int
    enable_mask_detection: bool
    face_recognition_tolerance: float


@dataclass(slots=True)
class CameraDevice:
    index: int
    label: str


@dataclass(slots=True)
class DailySummary:
    attendance_date: str
    total_students: int
    present_count: int
    absent_count: int
    records: list[AttendanceRecord]
    absentees: list[Student]


@dataclass(slots=True)
class DashboardStats:
    total_students: int
    total_instructors: int
    total_courses: int
    total_enrollments: int
    total_attendance_today: int


@dataclass(slots=True)
class UserSession:
    role: str
    user_id: int | None
    display_name: str
    email: str

from dataclasses import dataclass


@dataclass(slots=True)
class Student:
    id: int
    student_code: str
    full_name: str
    image_path: str
    encoding_path: str
    created_at: str


@dataclass(slots=True)
class AttendanceRecord:
    id: int
    student_id: int
    student_code: str
    full_name: str
    attendance_date: str
    check_in_time: str
    status: str


@dataclass(slots=True)
class AttendanceOutcome:
    student: Student
    created: bool

import sqlite3
from datetime import date, datetime
from pathlib import Path

from config import (
    DATE_FORMAT,
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_ADMIN_USERNAME,
    DEFAULT_SETTINGS,
    TIME_FORMAT,
)
from models import (
    AppSettings,
    AttendanceRecord,
    Course,
    DailySummary,
    DashboardStats,
    Enrollment,
    Instructor,
    Student,
)
from security import hash_password


class DatabaseManager:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS students (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_code TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL,
                    department TEXT NOT NULL DEFAULT '',
                    email TEXT NOT NULL DEFAULT '',
                    image_path TEXT NOT NULL,
                    encoding_path TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS instructors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    full_name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    department TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS courses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    course_code TEXT NOT NULL UNIQUE,
                    course_name TEXT NOT NULL,
                    instructor_id INTEGER NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (instructor_id) REFERENCES instructors(id)
                );

                CREATE TABLE IF NOT EXISTS enrollments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id INTEGER NOT NULL,
                    course_id INTEGER NOT NULL,
                    enrolled_at TEXT NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(student_id, course_id),
                    FOREIGN KEY (student_id) REFERENCES students(id),
                    FOREIGN KEY (course_id) REFERENCES courses(id)
                );

                CREATE TABLE IF NOT EXISTS attendance_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id INTEGER NOT NULL,
                    course_id INTEGER NOT NULL,
                    instructor_id INTEGER NOT NULL,
                    attendance_date TEXT NOT NULL,
                    check_in_time TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'Present',
                    UNIQUE(student_id, course_id, attendance_date),
                    FOREIGN KEY (student_id) REFERENCES students(id),
                    FOREIGN KEY (course_id) REFERENCES courses(id),
                    FOREIGN KEY (instructor_id) REFERENCES instructors(id)
                );

                CREATE TABLE IF NOT EXISTS admin_users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT ''
                );
                """
            )
            self._ensure_student_column(connection, "department", "TEXT NOT NULL DEFAULT ''")
            self._ensure_student_column(connection, "email", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "students", "deleted", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(connection, "instructors", "deleted", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(connection, "courses", "deleted", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(connection, "enrollments", "deleted", "INTEGER NOT NULL DEFAULT 0")
            self._seed_default_admin(connection)
            self._seed_default_settings(connection)

    def _ensure_student_column(
        self, connection: sqlite3.Connection, column_name: str, column_definition: str
    ) -> None:
        existing_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(students)").fetchall()
        }
        if column_name not in existing_columns:
            connection.execute(
                f"ALTER TABLE students ADD COLUMN {column_name} {column_definition}"
            )

    def _ensure_column(
        self, connection: sqlite3.Connection, table_name: str, column_name: str, column_definition: str
    ) -> None:
        existing_columns = {
            row["name"]
            for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
        if column_name not in existing_columns:
            connection.execute(
                f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_definition}"
            )

    def _seed_default_admin(self, connection: sqlite3.Connection) -> None:
        existing = connection.execute(
            "SELECT id FROM admin_users WHERE username = ?",
            (DEFAULT_ADMIN_USERNAME,),
        ).fetchone()
        if existing:
            return

        connection.execute(
            """
            INSERT INTO admin_users (username, password_hash, created_at)
            VALUES (?, ?, ?)
            """,
            (
                DEFAULT_ADMIN_USERNAME,
                hash_password(DEFAULT_ADMIN_PASSWORD),
                datetime.now().isoformat(timespec="seconds"),
            ),
        )

    def _seed_default_settings(self, connection: sqlite3.Connection) -> None:
        for key, value in DEFAULT_SETTINGS.items():
            connection.execute(
                """
                INSERT INTO app_settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO NOTHING
                """,
                (key, value),
            )

    def add_student(
        self,
        student_code: str,
        full_name: str,
        department: str,
        email: str,
        image_path: str,
        encoding_path: str,
    ) -> Student:
        created_at = datetime.now().isoformat(timespec="seconds")

        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO students (
                    student_code,
                    full_name,
                    department,
                    email,
                    image_path,
                    encoding_path,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    student_code,
                    full_name,
                    department,
                    email,
                    image_path,
                    encoding_path,
                    created_at,
                ),
            )
            student_id = cursor.lastrowid

        return Student(
            id=student_id,
            student_code=student_code,
            full_name=full_name,
            department=department,
            email=email,
            image_path=image_path,
            encoding_path=encoding_path,
            created_at=created_at,
        )

    def get_student_by_code(self, student_code: str) -> Student | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM students WHERE student_code = ?",
                (student_code,),
            ).fetchone()

        return self._student_from_row(row) if row else None

    def list_students(self) -> list[Student]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM students WHERE deleted = 0 ORDER BY full_name COLLATE NOCASE ASC"
            ).fetchall()

        return [self._student_from_row(row) for row in rows]

    def list_deleted_students(self) -> list[Student]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM students WHERE deleted = 1 ORDER BY full_name COLLATE NOCASE ASC"
            ).fetchall()

        return [self._student_from_row(row) for row in rows]

    def count_students(self) -> int:
        return self._count_query("SELECT COUNT(*) AS total FROM students")

    def get_student(self, student_id: int) -> Student | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM students WHERE id = ?",
                (student_id,),
            ).fetchone()
        return self._student_from_row(row) if row else None

    def update_student(
        self,
        student_id: int,
        student_code: str,
        full_name: str,
        department: str,
        email: str,
    ) -> Student:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE students
                SET student_code = ?, full_name = ?, department = ?, email = ?
                WHERE id = ?
                """,
                (student_code, full_name, department, email, student_id),
            )
        student = self.get_student(student_id)
        if student is None:
            raise RuntimeError(f"Student with ID {student_id} not found.")
        return student

    def delete_student(self, student_id: int) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE students SET deleted = 1 WHERE id = ?", (student_id,))

    def restore_student(self, student_id: int) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE students SET deleted = 0 WHERE id = ?", (student_id,))

    def add_instructor(
        self, full_name: str, email: str, department: str, password_hash: str
    ) -> Instructor:
        created_at = datetime.now().isoformat(timespec="seconds")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO instructors (full_name, email, department, password_hash, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (full_name, email, department, password_hash, created_at),
            )
            instructor_id = cursor.lastrowid

        return Instructor(
            id=instructor_id,
            full_name=full_name,
            email=email,
            department=department,
            created_at=created_at,
        )

    def list_instructors(self) -> list[Instructor]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, full_name, email, department, created_at
                FROM instructors
                WHERE deleted = 0
                ORDER BY full_name COLLATE NOCASE ASC
                """
            ).fetchall()
        return [self._instructor_from_row(row) for row in rows]

    def get_instructor_by_email(self, email: str) -> Instructor | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, full_name, email, department, created_at
                FROM instructors
                WHERE email = ?
                """,
                (email,),
            ).fetchone()
        return self._instructor_from_row(row) if row else None
    def get_instructor(self, instructor_id: int) -> Instructor | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, full_name, email, department, created_at
                FROM instructors
                WHERE id = ?
                """,
                (instructor_id,),
            ).fetchone()
        return self._instructor_from_row(row) if row else None

    def update_instructor(
        self,
        instructor_id: int,
        full_name: str,
        email: str,
        department: str,
    ) -> Instructor:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE instructors
                SET full_name = ?, email = ?, department = ?
                WHERE id = ?
                """,
                (full_name, email, department, instructor_id),
            )
        instructor = self.get_instructor(instructor_id)
        if instructor is None:
            raise RuntimeError(f"Instructor with ID {instructor_id} not found.")
        return instructor

    def delete_instructor(self, instructor_id: int) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE instructors SET deleted = 1 WHERE id = ?", (instructor_id,))

    def restore_instructor(self, instructor_id: int) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE instructors SET deleted = 0 WHERE id = ?", (instructor_id,))
    def get_instructor(self, instructor_id: int) -> Instructor | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, full_name, email, department, created_at
                FROM instructors
                WHERE id = ?
                """,
                (instructor_id,),
            ).fetchone()
        return self._instructor_from_row(row) if row else None

    def get_instructor_password_hash(self, email: str) -> tuple[int, str] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, password_hash FROM instructors WHERE email = ?",
                (email,),
            ).fetchone()
        if not row:
            return None
        return int(row["id"]), str(row["password_hash"])

    def update_instructor_password(self, instructor_id: int, password_hash: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE instructors SET password_hash = ? WHERE id = ?",
                (password_hash, instructor_id),
            )

    def count_instructors(self) -> int:
        return self._count_query("SELECT COUNT(*) AS total FROM instructors")

    def add_course(
        self,
        course_code: str,
        course_name: str,
        instructor_id: int,
        description: str,
    ) -> Course:
        created_at = datetime.now().isoformat(timespec="seconds")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO courses (
                    course_code,
                    course_name,
                    instructor_id,
                    description,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (course_code, course_name, instructor_id, description, created_at),
            )
            course_id = cursor.lastrowid
            row = connection.execute(
                """
                SELECT
                    courses.id,
                    courses.course_code,
                    courses.course_name,
                    courses.instructor_id,
                    instructors.full_name AS instructor_name,
                    courses.description,
                    courses.created_at
                FROM courses
                INNER JOIN instructors ON instructors.id = courses.instructor_id
                WHERE courses.id = ?
                """,
                (course_id,),
            ).fetchone()

        return self._course_from_row(row)

    def list_courses(self, instructor_id: int | None = None) -> list[Course]:
        query = """
            SELECT
                courses.id,
                courses.course_code,
                courses.course_name,
                courses.instructor_id,
                instructors.full_name AS instructor_name,
                courses.description,
                courses.created_at
            FROM courses
            INNER JOIN instructors ON instructors.id = courses.instructor_id
            WHERE courses.deleted = 0
        """
        params: tuple[int, ...] = ()
        if instructor_id is not None:
            query += " AND courses.instructor_id = ?"
            params = (instructor_id,)
        query += " ORDER BY courses.course_name COLLATE NOCASE ASC"

        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self._course_from_row(row) for row in rows]

    def get_course(self, course_id: int) -> Course | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT
                    courses.id,
                    courses.course_code,
                    courses.course_name,
                    courses.instructor_id,
                    instructors.full_name AS instructor_name,
                    courses.description,
                    courses.created_at
                FROM courses
                INNER JOIN instructors ON instructors.id = courses.instructor_id
                WHERE courses.id = ?
                """,
                (course_id,),
            ).fetchone()
        return self._course_from_row(row) if row else None

    def update_course(
        self,
        course_id: int,
        course_code: str,
        course_name: str,
        instructor_id: int,
        description: str,
    ) -> Course:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE courses
                SET course_code = ?, course_name = ?, instructor_id = ?, description = ?
                WHERE id = ?
                """,
                (course_code, course_name, instructor_id, description, course_id),
            )
        course = self.get_course(course_id)
        if course is None:
            raise RuntimeError(f"Course with ID {course_id} not found.")
        return course

    def delete_course(self, course_id: int) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE courses SET deleted = 1 WHERE id = ?", (course_id,))

    def restore_course(self, course_id: int) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE courses SET deleted = 0 WHERE id = ?", (course_id,))

    def count_courses(self, instructor_id: int | None = None) -> int:
        if instructor_id is None:
            return self._count_query("SELECT COUNT(*) AS total FROM courses")
        return self._count_query(
            "SELECT COUNT(*) AS total FROM courses WHERE instructor_id = ?",
            (instructor_id,),
        )

    def enroll_student(self, student_id: int, course_id: int) -> Enrollment:
        enrolled_at = datetime.now().isoformat(timespec="seconds")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO enrollments (student_id, course_id, enrolled_at)
                VALUES (?, ?, ?)
                """,
                (student_id, course_id, enrolled_at),
            )
            enrollment_id = cursor.lastrowid
            row = connection.execute(
                """
                SELECT
                    enrollments.id,
                    enrollments.student_id,
                    enrollments.course_id,
                    students.student_code,
                    students.full_name,
                    courses.course_code,
                    courses.course_name,
                    enrollments.enrolled_at
                FROM enrollments
                INNER JOIN students ON students.id = enrollments.student_id
                INNER JOIN courses ON courses.id = enrollments.course_id
                WHERE enrollments.id = ?
                """,
                (enrollment_id,),
            ).fetchone()
        return self._enrollment_from_row(row)

    def list_enrollments(
        self, course_id: int | None = None, instructor_id: int | None = None
    ) -> list[Enrollment]:
        query = """
            SELECT
                enrollments.id,
                enrollments.student_id,
                enrollments.course_id,
                students.student_code,
                students.full_name,
                courses.course_code,
                courses.course_name,
                enrollments.enrolled_at
            FROM enrollments
            INNER JOIN students ON students.id = enrollments.student_id
            INNER JOIN courses ON courses.id = enrollments.course_id
            WHERE enrollments.deleted = 0
        """
        conditions: list[str] = []
        params: list[int] = []
        if course_id is not None:
            conditions.append("enrollments.course_id = ?")
            params.append(course_id)
        if instructor_id is not None:
            conditions.append("courses.instructor_id = ?")
            params.append(instructor_id)
        if conditions:
            query += " AND " + " AND ".join(conditions)
        query += " ORDER BY courses.course_name COLLATE NOCASE ASC, students.full_name COLLATE NOCASE ASC"

        with self._connect() as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [self._enrollment_from_row(row) for row in rows]

    def count_enrollments(self, instructor_id: int | None = None) -> int:
        if instructor_id is None:
            return self._count_query("SELECT COUNT(*) AS total FROM enrollments")
        return self._count_query(
            """
            SELECT COUNT(*) AS total
            FROM enrollments
            INNER JOIN courses ON courses.id = enrollments.course_id
            WHERE courses.instructor_id = ?
            """,
            (instructor_id,),
        )

    def list_students_by_course(self, course_id: int) -> list[Student]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT students.*
                FROM students
                INNER JOIN enrollments ON enrollments.student_id = students.id
                WHERE enrollments.course_id = ?
                ORDER BY students.full_name COLLATE NOCASE ASC
                """,
                (course_id,),
            ).fetchall()
        return [self._student_from_row(row) for row in rows]

    def delete_enrollment(self, enrollment_id: int) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE enrollments SET deleted = 1 WHERE id = ?",
                (enrollment_id,),
            )

    def restore_enrollment(self, enrollment_id: int) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE enrollments SET deleted = 0 WHERE id = ?",
                (enrollment_id,),
            )

    def mark_attendance(
        self,
        student_id: int,
        course_id: int,
        instructor_id: int,
        attendance_date: date | None = None,
    ) -> bool:
        attendance_date = attendance_date or date.today()
        date_value = attendance_date.strftime(DATE_FORMAT)
        check_in_time = datetime.now().strftime(TIME_FORMAT)

        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO attendance_records (
                        student_id,
                        course_id,
                        instructor_id,
                        attendance_date,
                        check_in_time,
                        status
                    )
                    VALUES (?, ?, ?, ?, ?, 'Present')
                    """,
                    (student_id, course_id, instructor_id, date_value, check_in_time),
                )
        except sqlite3.IntegrityError:
            return False
        return True

    def get_attendance_records(
        self,
        attendance_date: str | None = None,
        course_id: int | None = None,
        instructor_id: int | None = None,
    ) -> list[AttendanceRecord]:
        query = """
            SELECT
                attendance_records.id,
                attendance_records.student_id,
                attendance_records.course_id,
                attendance_records.instructor_id,
                students.student_code,
                students.full_name,
                courses.course_code,
                courses.course_name,
                instructors.full_name AS instructor_name,
                attendance_records.attendance_date,
                attendance_records.check_in_time,
                attendance_records.status
            FROM attendance_records
            INNER JOIN students ON students.id = attendance_records.student_id
            INNER JOIN courses ON courses.id = attendance_records.course_id
            INNER JOIN instructors ON instructors.id = attendance_records.instructor_id
        """
        conditions: list[str] = []
        params: list[object] = []
        if attendance_date:
            conditions.append("attendance_records.attendance_date = ?")
            params.append(attendance_date)
        if course_id is not None:
            conditions.append("attendance_records.course_id = ?")
            params.append(course_id)
        if instructor_id is not None:
            conditions.append("attendance_records.instructor_id = ?")
            params.append(instructor_id)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY attendance_records.attendance_date DESC, courses.course_name COLLATE NOCASE ASC, attendance_records.check_in_time DESC"

        with self._connect() as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [self._attendance_from_row(row) for row in rows]

    def get_absent_students(
        self,
        attendance_date: str,
        course_id: int | None = None,
        instructor_id: int | None = None,
    ) -> list[Student]:
        if course_id is not None:
            query = """
                SELECT students.*
                FROM students
                INNER JOIN enrollments ON enrollments.student_id = students.id
                WHERE enrollments.course_id = ?
                AND students.id NOT IN (
                    SELECT student_id
                    FROM attendance_records
                    WHERE course_id = ?
                    AND attendance_date = ?
                )
                ORDER BY students.full_name COLLATE NOCASE ASC
            """
            params: tuple[object, ...] = (course_id, course_id, attendance_date)
        elif instructor_id is not None:
            query = """
                SELECT DISTINCT students.*
                FROM students
                INNER JOIN enrollments ON enrollments.student_id = students.id
                INNER JOIN courses ON courses.id = enrollments.course_id
                WHERE courses.instructor_id = ?
                AND students.id NOT IN (
                    SELECT student_id
                    FROM attendance_records
                    WHERE instructor_id = ?
                    AND attendance_date = ?
                )
                ORDER BY students.full_name COLLATE NOCASE ASC
            """
            params = (instructor_id, instructor_id, attendance_date)
        else:
            query = """
                SELECT *
                FROM students
                WHERE id NOT IN (
                    SELECT student_id
                    FROM attendance_records
                    WHERE attendance_date = ?
                )
                ORDER BY full_name COLLATE NOCASE ASC
            """
            params = (attendance_date,)

        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self._student_from_row(row) for row in rows]

    def get_daily_summary(
        self,
        attendance_date: str,
        course_id: int | None = None,
        instructor_id: int | None = None,
    ) -> DailySummary:
        records = self.get_attendance_records(attendance_date, course_id, instructor_id)
        absentees = self.get_absent_students(attendance_date, course_id, instructor_id)

        if course_id is not None:
            total_students = len(self.list_students_by_course(course_id))
        elif instructor_id is not None:
            total_students = self._count_query(
                """
                SELECT COUNT(DISTINCT enrollments.student_id) AS total
                FROM enrollments
                INNER JOIN courses ON courses.id = enrollments.course_id
                WHERE courses.instructor_id = ?
                """,
                (instructor_id,),
            )
        else:
            total_students = self.count_students()

        present_count = len(records)
        unique_present_count = len({record.student_id for record in records})
        absent_count = max(total_students - unique_present_count, 0)

        return DailySummary(
            attendance_date=attendance_date,
            total_students=total_students,
            present_count=present_count,
            absent_count=absent_count,
            records=records,
            absentees=absentees,
        )

    def get_dashboard_stats(self, instructor_id: int | None = None) -> DashboardStats:
        if instructor_id is None:
            return DashboardStats(
                total_students=self.count_students(),
                total_instructors=self.count_instructors(),
                total_courses=self.count_courses(),
                total_enrollments=self.count_enrollments(),
                total_attendance_today=self._count_query(
                    """
                    SELECT COUNT(*) AS total
                    FROM attendance_records
                    WHERE attendance_date = ?
                    """,
                    (date.today().strftime(DATE_FORMAT),),
                ),
            )

        return DashboardStats(
            total_students=self._count_query(
                """
                SELECT COUNT(DISTINCT enrollments.student_id) AS total
                FROM enrollments
                INNER JOIN courses ON courses.id = enrollments.course_id
                WHERE courses.instructor_id = ?
                """,
                (instructor_id,),
            ),
            total_instructors=1,
            total_courses=self.count_courses(instructor_id),
            total_enrollments=self.count_enrollments(instructor_id),
            total_attendance_today=self._count_query(
                """
                SELECT COUNT(*) AS total
                FROM attendance_records
                WHERE instructor_id = ?
                AND attendance_date = ?
                """,
                (instructor_id, date.today().strftime(DATE_FORMAT)),
            ),
        )

    def get_admin_password_hash(self, username: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT password_hash FROM admin_users WHERE username = ?",
                (username,),
            ).fetchone()
        return str(row["password_hash"]) if row else None

    def update_admin_password(self, username: str, password_hash: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE admin_users SET password_hash = ? WHERE username = ?",
                (password_hash, username),
            )

    def get_app_settings(self) -> AppSettings:
        with self._connect() as connection:
            rows = connection.execute("SELECT key, value FROM app_settings").fetchall()

        values = {row["key"]: row["value"] for row in rows}
        merged = {**DEFAULT_SETTINGS, **values}
        return AppSettings(
            smtp_host=merged["smtp_host"],
            smtp_port=int(merged["smtp_port"] or DEFAULT_SETTINGS["smtp_port"]),
            smtp_username=merged["smtp_username"],
            smtp_password=merged["smtp_password"],
            email_sender=merged["email_sender"],
            email_recipients=merged["email_recipients"],
            auto_email_reports=merged["auto_email_reports"] == "1",
            default_camera_index=int(
                merged["default_camera_index"] or DEFAULT_SETTINGS["default_camera_index"]
            ),
            enable_mask_detection=merged["enable_mask_detection"] == "1",
            face_recognition_tolerance=float(
                merged["face_recognition_tolerance"] or DEFAULT_SETTINGS["face_recognition_tolerance"]
            ),
        )

    def save_app_settings(self, settings: dict[str, str]) -> None:
        with self._connect() as connection:
            for key, value in settings.items():
                connection.execute(
                    """
                    INSERT INTO app_settings (key, value)
                    VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (key, value),
                )

    def _count_query(self, query: str, params: tuple[object, ...] = ()) -> int:
        with self._connect() as connection:
            row = connection.execute(query, params).fetchone()
        return int(row["total"])

    @staticmethod
    def _student_from_row(row: sqlite3.Row | None) -> Student:
        if row is None:
            raise ValueError("Student row cannot be None.")
        return Student(
            id=row["id"],
            student_code=row["student_code"],
            full_name=row["full_name"],
            department=row["department"],
            email=row["email"],
            image_path=row["image_path"],
            encoding_path=row["encoding_path"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _instructor_from_row(row: sqlite3.Row | None) -> Instructor:
        if row is None:
            raise ValueError("Instructor row cannot be None.")
        return Instructor(
            id=row["id"],
            full_name=row["full_name"],
            email=row["email"],
            department=row["department"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _course_from_row(row: sqlite3.Row | None) -> Course:
        if row is None:
            raise ValueError("Course row cannot be None.")
        return Course(
            id=row["id"],
            course_code=row["course_code"],
            course_name=row["course_name"],
            instructor_id=row["instructor_id"],
            instructor_name=row["instructor_name"],
            description=row["description"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _enrollment_from_row(row: sqlite3.Row | None) -> Enrollment:
        if row is None:
            raise ValueError("Enrollment row cannot be None.")
        return Enrollment(
            id=row["id"],
            student_id=row["student_id"],
            course_id=row["course_id"],
            student_code=row["student_code"],
            full_name=row["full_name"],
            course_code=row["course_code"],
            course_name=row["course_name"],
            enrolled_at=row["enrolled_at"],
        )

    @staticmethod
    def _attendance_from_row(row: sqlite3.Row | None) -> AttendanceRecord:
        if row is None:
            raise ValueError("Attendance row cannot be None.")
        return AttendanceRecord(
            id=row["id"],
            student_id=row["student_id"],
            course_id=row["course_id"],
            instructor_id=row["instructor_id"],
            student_code=row["student_code"],
            full_name=row["full_name"],
            course_code=row["course_code"],
            course_name=row["course_name"],
            instructor_name=row["instructor_name"],
            attendance_date=row["attendance_date"],
            check_in_time=row["check_in_time"],
            status=row["status"],
        )

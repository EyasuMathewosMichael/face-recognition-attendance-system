# Professional Face Recognition Attendance Platform

This project is now structured as a professional course-based attendance system built with Python, Tkinter, SQLite, OpenCV, and `face_recognition`. It supports multiple instructors, multiple courses, course enrollments, role-based dashboards, and course-specific face-recognition attendance.

## Core Capabilities

- Administrator login and protected platform settings
- Instructor login with instructor-specific course dashboard
- Multiple instructors and multiple courses
- Course-to-instructor assignment
- Student registration with face capture and department details
- Course enrollments through a proper many-to-many model
- Course-based attendance marking
- Only enrolled students are recognized for the active course session
- Daily attendance reports with CSV export and email delivery
- Multiple camera support
- Modernized Tkinter interface with role-based workspaces

## Data Model

The platform is built around these main entities:

- `students`
- `instructors`
- `courses`
- `enrollments`
- `attendance_records`
- `admin_users`
- `app_settings`

Relationships:

- One instructor can teach many courses
- One course can contain many students
- One student can belong to many courses
- Attendance is recorded per student, per course, per day

## Project Files

```text
app.py
config.py
database.py
face_engine.py
gui.py
models.py
security.py
services.py
setup_windows.bat
PROJECT_PROPOSAL.md
requirements.txt
```

## Installation

```bash
pip install -r requirements.txt
```

For Windows, the working setup shortcut is:

```bat
setup_windows.bat
```

## Run

```bash
python app.py
```

Default administrator login:

- Username: `admin`
- Password: `admin123`

Default instructor password for newly created instructors:

- `teach123`

## Workflow

### Administrator Workflow

1. Sign in as admin.
2. Create instructors.
3. Create courses and assign them to instructors.
4. Register students and capture their face data.
5. Enroll students into the correct courses.
6. Review system-wide reports and platform settings.

### Instructor Workflow

1. Sign in with instructor email and password.
2. Open the **Course Attendance** tab.
3. Select one of the assigned courses.
4. Start the attendance session.
5. The system recognizes only students enrolled in that course.
6. Review course reports and export or email them if needed.

## Reports

The system supports:

- Admin-wide attendance reports
- Instructor-specific course reports
- CSV export
- SMTP email delivery
- Absent-student visibility inside the selected course scope

## Notes

- Attendance is recorded per course, not globally.
- Face recognition quality still depends on lighting, camera quality, and face visibility.
- The mask overlay remains experimental and should be treated as a heuristic feature.
- Instructor accounts are created from the admin dashboard.

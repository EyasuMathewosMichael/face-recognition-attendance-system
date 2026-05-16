# Professional Face Recognition Attendance System

A desktop attendance management platform built with Python, Tkinter, PostgreSQL, OpenCV, and `face_recognition`. Supports multiple instructors, multiple courses, course-based face recognition attendance, role-based dashboards, reporting, and CSV/email export.

---

## Table of Contents

1. [System Overview](#system-overview)
2. [Architecture](#architecture)
3. [Data Model](#data-model)
4. [Installation](#installation)
5. [Database Setup](#database-setup)
6. [Running the Application](#running-the-application)
7. [Default Credentials](#default-credentials)
8. [Administrator Workspace](#administrator-workspace)
9. [Instructor Workspace](#instructor-workspace)
10. [Face Recognition](#face-recognition)
11. [Reports and Export](#reports-and-export)
12. [Settings](#settings)
13. [Keyboard Shortcuts](#keyboard-shortcuts)
14. [Project Structure](#project-structure)
15. [Configuration Reference](#configuration-reference)
16. [Building the Executable](#building-the-executable)
17. [Known Limitations](#known-limitations)

---

## System Overview

The system provides two role-based workspaces:

- **Administrator** — manages instructors, courses, students, enrollments, system-wide reports, and platform settings.
- **Instructor** — runs face-recognition attendance sessions for their assigned courses, views course reports, and manages their profile.

Attendance is recorded **per student, per course, per day**. A student can only be marked present for a course they are enrolled in. The same face cannot be registered under two different student accounts.

---

## Architecture

```
app.py              Entry point
gui.py              Tkinter UI — all windows, tabs, and widgets
services.py         Business logic layer
database.py         PostgreSQL data access layer
face_engine.py      OpenCV + face_recognition wrapper
models.py           Dataclasses for all domain objects
security.py         Password hashing and verification (bcrypt)
config.py           Paths, constants, and environment variables
```

**Layer flow:**

```
GUI (gui.py)
  └── AttendanceService (services.py)
        ├── DatabaseManager (database.py)  ← PostgreSQL
        └── FaceEngine (face_engine.py)    ← OpenCV / face_recognition
```

---

## Data Model

### Tables

| Table | Description |
|---|---|
| `students` | Registered students with face image and encoding paths |
| `instructors` | Instructor accounts with hashed passwords |
| `courses` | Courses assigned to instructors |
| `enrollments` | Many-to-many: students ↔ courses |
| `attendance_records` | One record per student per course per day |
| `admin_users` | Administrator account(s) |
| `app_settings` | Key-value platform configuration |

### Relationships

- One instructor → many courses
- One course → many enrolled students (via `enrollments`)
- One student → many courses (via `enrollments`)
- One attendance record → one student + one course + one date

### Soft Deletes

Students, instructors, courses, and enrollments use a `deleted` flag (`0` = active, `1` = deleted). Attendance records are hard-deleted when removed by an admin.

---

## Installation

### Requirements

- Python 3.11 or later
- PostgreSQL 13 or later
- Windows (recommended) or Linux

### Python Dependencies

```bash
pip install -r requirements.txt
```

Key packages:

| Package | Purpose |
|---|---|
| `psycopg2` | PostgreSQL driver |
| `opencv-python` | Camera access and face detection |
| `face-recognition` | Face encoding and matching |
| `dlib` | Required by face-recognition |
| `numpy` | Numerical operations |
| `bcrypt` | Password hashing |
| `Pillow` | Image handling |

### Windows Quick Setup

```bat
setup_windows.bat
```

This installs all dependencies including `dlib-bin` (pre-compiled, no build tools needed).

---

## Database Setup

1. Install and start PostgreSQL.
2. Create a database:

```sql
CREATE DATABASE attendance;
```

3. Set connection details via environment variables (or edit `config.py`):

```bash
set DB_HOST=localhost
set DB_PORT=5432
set DB_NAME=attendance
set DB_USER=postgres
set DB_PASSWORD=yourpassword
```

The application creates all tables automatically on first run.

---

## Running the Application

```bash
python app.py
```

Or run the compiled executable:

```
dist/AttendanceSystem.exe
```

---

## Default Credentials

| Role | Identity | Password |
|---|---|---|
| Administrator | `admin` | `admin123` |
| Instructor (new) | *(email set by admin)* | `teach123` |

Change the admin password from **Settings → Administrator Password** after first login.

---

## Administrator Workspace

### Overview Tab

Displays five summary cards (Students, Instructors, Courses, Enrollments, Today's Marks) and a live **Today's Attendance by Course** table showing present, absent, and enrolled counts per course for the current day.

### Students Tab

**Register Student form:**
- Student ID, Full Name, Department, Email
- Camera selection and face capture
- The system rejects duplicate student IDs and duplicate faces
- Edit mode is indicated by an amber label; press **Escape** or click **Cancel Edit** to exit

**Registered Students table:**
- Search by any field
- Sort by column header
- Double-click a row to edit
- **Edit Selected** / **Delete Selected** / **View History** buttons

**View History** opens a popup showing all attendance records for the selected student across all courses and dates, with a summary line showing total days present out of total days recorded.

### Instructors Tab

**Add Instructor form:**
- Full Name, Email, Department, Initial Password
- Edit mode with Cancel Edit button and amber indicator label

**Instructor Directory table:**
- Search, sort, edit, delete

### Courses & Enrollment Tab

**Create Course form:**
- Course Code, Course Name, Description, Instructor assignment
- Edit mode with Cancel Edit button

**Enroll Student Into Course form:**
- Student dropdown, Course dropdown
- **Enroll Student** button
- **View Enrolled for Course** button — shows a popup of all students currently enrolled in the selected course

**Courses table:** Edit, Delete, View Enrolled buttons

**Enrollments table:** Search, Delete Selected

### Reports Tab

**Filters:** From date, To date, Course, Instructor

Results are merged across the full date range.

**Summary cards:** Students in Scope, Present Records, Absent Students

**Attendance Records table:**
- Columns: ID, Student, C.Code, Course, Instructor, Time, Status
- **Delete Selected Record** — permanently removes the selected attendance record

**Absent Students panel:**
- Columns: Student ID, Full Name
- **Export Absent CSV** — exports the absent students list to a CSV file

**Buttons:** Refresh, Export CSV (full records), Email Report

### Settings Tab

**Email & Notification Settings:**
- SMTP Host, Port, Username, Password
- Sender Email, Recipients (comma-separated)
- Auto-email toggle

**Platform Controls:**
- Default Camera selection
- Mask detection toggle (experimental)
- Face Tolerance (0.0–1.0, default 0.4)
- Save Settings button

**Administrator Password:**
- Change admin password (requires current password)

---

## Instructor Workspace

### Overview Tab

Summary cards (My Students, My Courses, Enrollments, Today's Marks) and a **My Courses** table.

Action buttons below the table:
- **Start Attendance** — switches to the Course Attendance tab with the selected course pre-loaded
- **View Enrolled** — shows a popup of enrolled students for the selected course

### Course Attendance Tab

**Session controls:**
- Course selection, Camera selection
- Mask detection toggle
- **Start Attendance Session** — opens the camera window and runs face recognition
- **Refresh View** button

**Course Roster table:**
- Shows all students enrolled in the selected course
- **Mark Selected Present** — manually marks the selected student as present for today without face recognition (useful when camera fails or a student is not recognized)

**Session Summary table:**
- Columns: ID, Student, Course, Status, Mask
- Populated after each attendance session
- Shows "Present" or "Already marked" per student

### Course Reports Tab

**Filters:** From date, To date, Course

**Summary cards:** Students in Scope, Present Records, Absent Students

**Attendance Records table** and **Absent Students panel** (same layout as admin reports)

**Buttons:** Refresh, Export CSV, Email Report, Export Absent CSV

### Profile Tab

- Edit Full Name and Department
- Change password (requires current password)

---

## Face Recognition

### Registration

1. Admin fills in student details and clicks **Capture Face & Register**.
2. The camera opens. A green rectangle appears around detected faces.
3. Press **Space** to capture (exactly one face must be visible).
4. The system encodes the face and checks it against all existing encodings.
5. If the face matches an existing student (within the configured tolerance), registration is rejected with the matching student's name.
6. If no match is found, the encoding is saved and the student is registered.

### Attendance

1. Instructor selects a course and clicks **Start Attendance Session**.
2. The camera opens and scans faces in real time.
3. Only students enrolled in the selected course are recognized.
4. Each recognized student is marked present once per day per course.
5. Press **Q** to end the session.

### Face Tolerance

Configured in Settings. Lower values = stricter matching (fewer false positives, more false negatives). Default is `0.4`. Typical range: `0.35`–`0.55`.

### Mask Detection (Experimental)

When enabled, the system attempts to detect whether a face mask is worn by checking for smile-region features in the lower half of the face. This is a heuristic and not reliable for access control.

---

## Reports and Export

### Date Range

Both admin and instructor reports support a **From / To** date range. All records within the range are merged into a single view.

### CSV Export

- **Export CSV** — exports all attendance records for the selected filters and date range
- **Export Absent CSV** — exports only the absent students list

CSV columns for attendance records:

```
Student ID, Student Name, Course Code, Course Name, Instructor, Attendance Date, Check-in Time, Status
```

CSV columns for absent students:

```
Student ID, Full Name, Department, Email
```

### Email Report

Sends a plain-text attendance summary to the configured recipients via SMTP. Instructors receive the report at their own email address. Admins send to the configured recipient list.

---

## Settings

| Setting | Description | Default |
|---|---|---|
| SMTP Host | Mail server hostname | *(empty)* |
| SMTP Port | Mail server port | `587` |
| SMTP Username | Auth username | *(empty)* |
| SMTP Password | Auth password | *(empty)* |
| Sender Email | From address | *(empty)* |
| Recipients | Comma-separated To addresses | *(empty)* |
| Auto-email | Send report automatically after each session | Off |
| Default Camera | Camera index used for capture | `0` |
| Mask Detection | Enable experimental mask overlay | Off |
| Face Tolerance | Recognition strictness (0.0–1.0) | `0.4` |

---

## Keyboard Shortcuts

| Key | Action |
|---|---|
| **Escape** | Cancel current edit mode (Students / Instructors / Courses) |
| **Enter** (on password field) | Submit login form |

---

## Project Structure

```
├── app.py                  Entry point
├── gui.py                  Full Tkinter UI
├── services.py             Business logic
├── database.py             PostgreSQL data access
├── face_engine.py          Face capture and recognition
├── models.py               Domain dataclasses
├── security.py             bcrypt password hashing
├── config.py               Configuration and paths
├── requirements.txt        Python dependencies
├── setup_windows.bat       Windows dependency installer
├── attendance.spec         PyInstaller build spec
├── data/
│   ├── face_images/        Captured student face photos (.jpg)
│   └── encodings/          Face encoding arrays (.npy)
├── exports/                Generated CSV reports
└── dist/
    └── AttendanceSystem.exe  Compiled Windows executable
```

---

## Configuration Reference

All configuration is in `config.py`. Database connection details can be overridden with environment variables:

| Variable | Default | Description |
|---|---|---|
| `DB_HOST` | `localhost` | PostgreSQL host |
| `DB_PORT` | `5432` | PostgreSQL port |
| `DB_NAME` | `attendance` | Database name |
| `DB_USER` | `postgres` | Database user |
| `DB_PASSWORD` | *(empty)* | Database password |

---

## Building the Executable

Requires PyInstaller:

```bash
pip install pyinstaller
```

Build:

```bash
python -m PyInstaller attendance.spec --noconfirm
```

Output: `dist/AttendanceSystem.exe`

The spec file bundles `face_recognition_models` and `dlib` data files. Update the paths in `attendance.spec` if your Python environment is in a different location.

---

## Known Limitations

- **Single admin account** — only one administrator account is supported. Multiple admin accounts cannot be created from the UI.
- **No attendance edit** — instructors cannot edit attendance records. Admins can delete records from the Reports tab.
- **Face quality** — recognition accuracy depends on lighting, camera resolution, and face angle. Poor conditions increase false negatives.
- **Mask detection** — the mask overlay is experimental and based on smile detection heuristics. It should not be used for access control decisions.
- **No multi-day session** — each attendance session marks students for the current day only. Past dates can be viewed in reports but not retroactively marked via face recognition (use manual marking instead).
- **PostgreSQL required** — the system requires a running PostgreSQL instance. There is no SQLite fallback.

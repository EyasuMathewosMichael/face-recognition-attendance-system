from datetime import date, datetime
from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from config import (
    DATE_FORMAT,
    DB_HOST,
    DB_PORT,
    DB_NAME,
    DB_USER,
    DB_PASSWORD,
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_ADMIN_USERNAME,
    DEFAULT_INSTRUCTOR_PASSWORD,
    ensure_directories,
)
from database import DatabaseManager
from face_engine import DependencyUnavailableError, FaceEngine
from models import CameraDevice, Course, DailySummary, UserSession
from services import AttendanceService


APP_BG = "#EDF3F9"
SURFACE_BG = "#FFFFFF"
HEADER_BG = "#0F172A"
HEADER_ACCENT = "#38BDF8"
TEXT_PRIMARY = "#102033"
TEXT_MUTED = "#5B6B80"


class ScrollableFrame(ttk.Frame):
    def __init__(self, container, *args, **kwargs):
        super().__init__(container, *args, **kwargs)
        self.canvas = tk.Canvas(self, bg=SURFACE_BG, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.scrollable_frame = ttk.Frame(self.canvas, style="TFrame")
        
        self.scrollable_frame.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        
        self.canvas.create_window((0, 0), window=self.scrollable_frame, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        
        # Enable mouse-wheel scrolling while the pointer is over this scrollable area.
        for widget in (self, self.canvas, self.scrollable_frame):
            widget.bind("<Enter>", self._bind_mousewheel)
            widget.bind("<Leave>", self._unbind_mousewheel)
    
    def _on_mousewheel(self, event):
        if event.delta:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        elif getattr(event, "num", None) == 4:
            self.canvas.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            self.canvas.yview_scroll(1, "units")

    def _bind_mousewheel(self, _event):
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind_all("<Button-4>", self._on_mousewheel)
        self.canvas.bind_all("<Button-5>", self._on_mousewheel)

    def _unbind_mousewheel(self, _event):
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")


class DateEntry(ttk.Frame):
    """A simple date picker widget: three spinboxes for year, month, day."""

    def __init__(self, parent, textvariable: tk.StringVar, date_format: str = "%Y-%m-%d", **kwargs):
        super().__init__(parent, **kwargs)
        self._var = textvariable
        self._fmt = date_format
        self._updating = False

        today = date.today()
        self._year = tk.IntVar(value=today.year)
        self._month = tk.IntVar(value=today.month)
        self._day = tk.IntVar(value=today.day)

        ttk.Spinbox(self, from_=2020, to=2099, textvariable=self._year, width=5,
                    command=self._on_spin).pack(side="left")
        ttk.Label(self, text="-").pack(side="left")
        ttk.Spinbox(self, from_=1, to=12, textvariable=self._month, width=3,
                    command=self._on_spin).pack(side="left")
        ttk.Label(self, text="-").pack(side="left")
        ttk.Spinbox(self, from_=1, to=31, textvariable=self._day, width=3,
                    command=self._on_spin).pack(side="left")

        self._year.trace_add("write", self._on_trace)
        self._month.trace_add("write", self._on_trace)
        self._day.trace_add("write", self._on_trace)
        self._var.trace_add("write", self._sync_from_var)
        self._sync_from_var()

    def _on_spin(self):
        self._push_to_var()

    def _on_trace(self, *_):
        if not self._updating:
            self._push_to_var()

    def _push_to_var(self):
        try:
            d = date(self._year.get(), self._month.get(), self._day.get())
            self._updating = True
            self._var.set(d.strftime(self._fmt))
            self._updating = False
        except ValueError:
            pass

    def _sync_from_var(self, *_):
        if self._updating:
            return
        try:
            d = datetime.strptime(self._var.get(), self._fmt).date()
            self._updating = True
            self._year.set(d.year)
            self._month.set(d.month)
            self._day.set(d.day)
            self._updating = False
        except ValueError:
            pass


class AttendanceApp(tk.Tk):
    def __init__(self, service: AttendanceService):
        super().__init__()
        self.service = service
        self.session: UserSession | None = None
        self.current_instructor = None

        self.camera_lookup: dict[str, int] = {}
        self.student_lookup: dict[str, str] = {}
        self.instructor_lookup: dict[str, int] = {}
        self.course_lookup: dict[str, int] = {}
        self.my_course_lookup: dict[str, int] = {}
        self.camera_devices: list[CameraDevice] = []

        # Compute responsive dimensions based on actual screen size
        self._sw = self.winfo_screenwidth()
        self._sh = self.winfo_screenheight()
        # Main window: 96% of screen, capped at 1380x860
        self._win_w = min(int(self._sw * 0.96), 1380)
        self._win_h = min(int(self._sh * 0.92), 860)
        # Login window: 85% of screen, capped at 1100x700
        self._login_w = min(int(self._sw * 0.85), 1100)
        self._login_h = min(int(self._sh * 0.88), 700)
        # Minimum usable size
        self._min_w = min(int(self._sw * 0.80), 1000)
        self._min_h = min(int(self._sh * 0.80), 640)
        # Tree row height and font scale
        self._small = self._sw < 1366
        self._tree_h = 7 if self._small else 10
        self._font_size = 9 if self._small else 10
        self._heading_size = 10 if self._small else 11

        self.title("Professional Face Recognition Attendance System")
        self.geometry(f"{self._win_w}x{self._win_h}")
        self.minsize(self._min_w, self._min_h)
        self.state("zoomed")  # start maximised
        self.configure(bg=APP_BG)
        self.bind("<FocusIn>", self._on_focus_in)

        self.style = ttk.Style(self)
        self._configure_styles()
        self._create_variables()
        self._build_login_screen()

    def _configure_styles(self) -> None:
        self.style.theme_use("clam")
        fs = self._font_size
        hs = self._heading_size
        self.style.configure("TFrame", background=APP_BG)
        self.style.configure("Panel.TLabelframe", background=SURFACE_BG, foreground=TEXT_PRIMARY)
        self.style.configure(
            "Panel.TLabelframe.Label",
            background=SURFACE_BG,
            foreground=TEXT_PRIMARY,
            font=("Segoe UI", hs, "bold"),
        )
        self.style.configure("TLabel", background=APP_BG, foreground=TEXT_PRIMARY, font=("Segoe UI", fs))
        self.style.configure("Muted.TLabel", background=APP_BG, foreground=TEXT_MUTED)
        row_h = 20 if self._small else 22
        self.style.configure("Treeview", rowheight=row_h, font=("Segoe UI", fs), fieldbackground=SURFACE_BG, background=SURFACE_BG)
        self.style.configure("Treeview.Heading", font=("Segoe UI", fs, "bold"))
        self.style.configure("TNotebook", background=APP_BG, borderwidth=0)
        tab_pad = (8, 5) if self._small else (12, 7)
        self.style.configure("TNotebook.Tab", padding=tab_pad, font=("Segoe UI", fs, "bold"))
        self.style.configure("TEntry", padding=3)
        self.style.configure("TCombobox", padding=3)

    def _create_variables(self) -> None:
        today_value = date.today().strftime(DATE_FORMAT)

        self.role_var = tk.StringVar(value="Administrator")
        self.login_identity_label_var = tk.StringVar(value="Admin Username")
        self.login_identity_var = tk.StringVar(value=DEFAULT_ADMIN_USERNAME)
        self.login_password_var = tk.StringVar()
        self.login_message_var = tk.StringVar(value="Sign in to access the platform.")
        self.status_var = tk.StringVar(value="Welcome. Sign in to continue.")

        self.student_code_var = tk.StringVar()
        self.student_name_var = tk.StringVar()
        self.student_department_var = tk.StringVar()
        self.student_email_var = tk.StringVar()
        self.editing_student_id = None
        self.editing_instructor_id = None
        self.editing_course_id = None
        self.student_camera_var = tk.StringVar()

        self.instructor_name_var = tk.StringVar()
        self.instructor_email_var = tk.StringVar()
        self.instructor_department_var = tk.StringVar()
        self.instructor_password_var = tk.StringVar(value=DEFAULT_INSTRUCTOR_PASSWORD)

        self.course_code_var = tk.StringVar()
        self.course_name_var = tk.StringVar()
        self.course_instructor_var = tk.StringVar()
        self.course_description_var = tk.StringVar()

        self.student_search_var = tk.StringVar()
        self.instructor_search_var = tk.StringVar()
        self.course_search_var = tk.StringVar()
        self.enrollment_search_var = tk.StringVar()

        self.enrollment_student_var = tk.StringVar()
        self.enrollment_course_var = tk.StringVar()

        self.admin_report_date_var = tk.StringVar(value=today_value)
        self.admin_report_course_var = tk.StringVar(value="All Courses")
        self.admin_report_instructor_var = tk.StringVar(value="All Instructors")

        self.smtp_host_var = tk.StringVar()
        self.smtp_port_var = tk.StringVar(value="587")
        self.smtp_username_var = tk.StringVar()
        self.smtp_password_var = tk.StringVar()
        self.email_sender_var = tk.StringVar()
        self.email_recipients_var = tk.StringVar()
        self.auto_email_var = tk.BooleanVar(value=False)
        self.default_camera_var = tk.StringVar()
        self.mask_detection_var = tk.BooleanVar(value=False)
        self.face_tolerance_var = tk.StringVar(value="0.4")
        self.admin_current_password_var = tk.StringVar()
        self.admin_new_password_var = tk.StringVar()

        self.instructor_attendance_course_var = tk.StringVar()
        self.instructor_attendance_camera_var = tk.StringVar()
        self.instructor_report_date_var = tk.StringVar(value=today_value)
        self.instructor_report_course_var = tk.StringVar(value="All My Courses")
        self.instructor_current_password_var = tk.StringVar()
        self.instructor_new_password_var = tk.StringVar()

        self.dashboard_students_var = tk.StringVar(value="0")
        self.dashboard_instructors_var = tk.StringVar(value="0")
        self.dashboard_courses_var = tk.StringVar(value="0")
        self.dashboard_enrollments_var = tk.StringVar(value="0")
        self.dashboard_today_var = tk.StringVar(value="0")

        self.instructor_dashboard_students_var = tk.StringVar(value="0")
        self.instructor_dashboard_courses_var = tk.StringVar(value="0")
        self.instructor_dashboard_enrollments_var = tk.StringVar(value="0")
        self.instructor_dashboard_today_var = tk.StringVar(value="0")

        self.admin_report_scope_var = tk.StringVar(value="0")
        self.admin_report_present_var = tk.StringVar(value="0")
        self.admin_report_absent_var = tk.StringVar(value="0")

        self.instructor_report_scope_var = tk.StringVar(value="0")
        self.instructor_report_present_var = tk.StringVar(value="0")
        self.instructor_report_absent_var = tk.StringVar(value="0")

        # Edit mode indicator labels (improvement #2)
        self.student_edit_label_var = tk.StringVar(value="")
        self.instructor_edit_label_var = tk.StringVar(value="")
        self.course_edit_label_var = tk.StringVar(value="")

        # Date range "to" variables for reports (improvement #4 / #9)
        self.admin_report_date_to_var = tk.StringVar(value=today_value)
        self.instructor_report_date_to_var = tk.StringVar(value=today_value)

    def _clear_window(self) -> None:
        for widget in self.winfo_children():
            widget.destroy()

    def _build_login_screen(self) -> None:
        self._clear_window()
        self.session = None
        self.current_instructor = None
        self.geometry(f"{self._login_w}x{self._login_h}")
        self.state("normal")

        shell = tk.Frame(self, bg=APP_BG)
        shell.pack(fill="both", expand=True, padx=20, pady=20)

        brand = tk.Frame(shell, bg=HEADER_BG)
        brand.pack(side="left", fill="both", expand=True, padx=(0, 18))

        tk.Label(
            brand,
            text="Professional Attendance Platform",
            bg=HEADER_BG,
            fg="white",
            font=("Segoe UI", 16 if self._small else 18, "bold"),
            anchor="w",
        ).pack(fill="x", padx=16, pady=(18, 6))
        tk.Label(
            brand,
            text=(
                "Course-based face recognition attendance for real institutions.\n"
                "Manage multiple instructors, multiple courses, and course-specific\n"
                "attendance from one polished desktop platform."
            ),
            bg=HEADER_BG,
            fg="#CBD5E1",
            font=("Segoe UI", 9 if self._small else 10),
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=16)
        tk.Frame(brand, bg=HEADER_ACCENT, height=2).pack(fill="x", padx=16, pady=(10, 10))

        for item in (
            "Role-based login for administrators and instructors",
            "Instructor-course assignments and course enrollments",
            "Course-based attendance with enrollment checks",
            "Modern dashboards, reporting, export, and email workflows",
        ):
            tk.Label(
                brand,
                text=f"• {item}",
                bg=HEADER_BG,
                fg="#E2E8F0",
                font=("Segoe UI", 9 if self._small else 10),
                anchor="w",
            ).pack(fill="x", padx=16, pady=2)

        card = tk.Frame(
            shell,
            bg=SURFACE_BG,
            highlightbackground="#D6E0EA",
            highlightthickness=1,
        )
        card.pack(side="left", fill="both", padx=(18, 0))

        tk.Label(
            card,
            text="Sign In",
            bg=SURFACE_BG,
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w", padx=20, pady=(18, 4))
        tk.Label(
            card,
            text="Choose your role and continue to the dashboard.",
            bg=SURFACE_BG,
            fg=TEXT_MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=20, pady=(0, 12))

        form = tk.Frame(card, bg=SURFACE_BG)
        form.pack(fill="x", padx=20)

        ttk.Label(form, text="Role", style="Muted.TLabel").grid(row=0, column=0, sticky="w", pady=3)
        role_combo = ttk.Combobox(
            form,
            textvariable=self.role_var,
            values=["Administrator", "Instructor"],
            state="readonly",
            width=28,
        )
        role_combo.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        role_combo.bind("<<ComboboxSelected>>", lambda _event: self._update_login_role())

        ttk.Label(form, textvariable=self.login_identity_label_var, style="Muted.TLabel").grid(row=2, column=0, sticky="w", pady=3)
        identity_entry = ttk.Entry(form, textvariable=self.login_identity_var, width=32)
        identity_entry.grid(row=3, column=0, sticky="ew", pady=(0, 8))

        ttk.Label(form, text="Password", style="Muted.TLabel").grid(row=4, column=0, sticky="w", pady=3)
        password_entry = ttk.Entry(form, textvariable=self.login_password_var, show="*", width=32)
        password_entry.grid(row=5, column=0, sticky="ew", pady=(0, 6))
        password_entry.bind("<Return>", lambda _event: self.login())

        tk.Label(
            form,
            textvariable=self.login_message_var,
            bg=SURFACE_BG,
            fg="#B91C1C",
            font=("Segoe UI", 9),
            justify="left",
            wraplength=300,
        ).grid(row=6, column=0, sticky="w", pady=(0, 10))

        button_row = tk.Frame(card, bg=SURFACE_BG)
        button_row.pack(fill="x", padx=20, pady=(4, 0))
        ttk.Button(button_row, text="Exit", command=self.destroy).pack(side="right")
        ttk.Button(button_row, text="Open Dashboard", command=self.login).pack(side="right", padx=(0, 8))

        self.login_hint_label = tk.Label(
            card,
            text="Admin demo: admin / admin123",
            bg=SURFACE_BG,
            fg=TEXT_MUTED,
            font=("Segoe UI", 9),
        )
        self.login_hint_label.pack(anchor="w", padx=20, pady=(12, 0))

        form.columnconfigure(0, weight=1)
        self._update_login_role()
        identity_entry.focus_set()

    def _update_login_role(self) -> None:
        if self.role_var.get() == "Administrator":
            self.login_identity_label_var.set("Admin Username")
            self.login_identity_var.set(DEFAULT_ADMIN_USERNAME)
            self.login_hint_label.configure(text=f"Admin demo: {DEFAULT_ADMIN_USERNAME} / {DEFAULT_ADMIN_PASSWORD}")
        else:
            self.login_identity_label_var.set("Instructor Email")
            self.login_identity_var.set("")
            self.login_hint_label.configure(
                text=f"Instructor accounts are created by the administrator. Default password: {DEFAULT_INSTRUCTOR_PASSWORD}"
            )
        self.login_password_var.set("")
        self.login_message_var.set("Sign in to access the platform.")

    def login(self) -> None:
        identity = self.login_identity_var.get().strip()
        password = self.login_password_var.get()

        if self.role_var.get() == "Administrator":
            session = self.service.authenticate_admin(identity, password)
        else:
            session = self.service.authenticate_instructor(identity, password)

        if session is None:
            self.login_message_var.set("Invalid credentials. Check your role, identity, and password.")
            self.login_password_var.set("")
            return

        self.session = session
        if session.role == "instructor":
            self.current_instructor = self.service.get_instructor_by_email(session.email)
        self._build_main_shell()

    def logout(self) -> None:
        self.login_password_var.set("")
        self.login_message_var.set("Sign in to access the platform.")
        self.status_var.set("Signed out.")
        self._build_login_screen()

    def _build_main_shell(self) -> None:
        settings = self.service.get_app_settings()
        self.smtp_host_var.set(settings.smtp_host)
        self.smtp_port_var.set(str(settings.smtp_port))
        self.smtp_username_var.set(settings.smtp_username)
        self.smtp_password_var.set(settings.smtp_password)
        self.email_sender_var.set(settings.email_sender)
        self.email_recipients_var.set(settings.email_recipients)
        self.auto_email_var.set(settings.auto_email_reports)
        self.mask_detection_var.set(settings.enable_mask_detection)
        self.face_tolerance_var.set(str(settings.face_recognition_tolerance))

        self._clear_window()
        self.geometry(f"{self._win_w}x{self._win_h}")
        self.state("zoomed")

        header = tk.Frame(self, bg=HEADER_BG, height=52 if self._small else 60)
        header.pack(fill="x")
        title_frame = tk.Frame(header, bg=HEADER_BG)
        title_frame.pack(side="left", fill="y", padx=14, pady=8)
        tk.Label(
            title_frame,
            text="Professional Attendance Platform",
            bg=HEADER_BG,
            fg="white",
            font=("Segoe UI", 13 if self._small else 16, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_frame,
            text="Administrator Workspace" if self.session and self.session.role == "admin" else "Instructor Workspace",
            bg=HEADER_BG,
            fg="#C7D2FE",
            font=("Segoe UI", 8 if self._small else 9),
        ).pack(anchor="w")

        right_header = tk.Frame(header, bg=HEADER_BG)
        right_header.pack(side="right", padx=16, pady=12)
        tk.Label(
            right_header,
            text=self.session.display_name if self.session else "",
            bg=HEADER_BG,
            fg="white",
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left", padx=(0, 12))
        ttk.Button(right_header, text="Switch Account", command=self.logout).pack(side="left")

        content = ttk.Frame(self, padding=(4, 4, 4, 2))
        content.pack(fill="both", expand=True)

        self.main_notebook = ttk.Notebook(content)
        self.main_notebook.pack(fill="both", expand=True)
        self.main_notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        # Global keyboard shortcuts
        self.bind("<Escape>", self._on_escape)

        if self.session and self.session.role == "admin":
            self.title(f"Attendance Platform — Admin: {self.session.display_name}")
            self._build_admin_workspace()
        else:
            self.title(f"Attendance Platform — {self.session.display_name if self.session else ''}")
            self._build_instructor_workspace()

        status_bar = ttk.Label(
            self,
            textvariable=self.status_var,
            anchor="w",
            relief="sunken",
            padding=(10, 6),
        )
        status_bar.pack(fill="x", side="bottom")

        self.refresh_cameras(preferred_index=settings.default_camera_index)
        self.refresh_all_views()

    def _add_tab(self, title: str) -> ttk.Frame:
        tab = ttk.Frame(self.main_notebook, padding=4)
        self.main_notebook.add(tab, text=title)
        tab.rowconfigure(0, weight=1)
        tab.columnconfigure(0, weight=1)
        return tab

    def _on_tab_changed(self, event) -> None:
        self.refresh_all_views()

    def _on_focus_in(self, event) -> None:
        # Only refresh when the main window itself regains focus, not when focus
        # moves between child widgets like tree rows and action buttons.
        if self.session and event.widget is self:
            self.refresh_all_views()

    def _build_admin_workspace(self) -> None:
        self.admin_dashboard_tab = self._add_tab("Overview")
        self.admin_students_tab = self._add_tab("Students")
        self.admin_instructors_tab = self._add_tab("Instructors")
        self.admin_courses_tab = self._add_tab("Courses & Enrollment")
        self.admin_reports_tab = self._add_tab("Reports")
        self.admin_settings_tab = self._add_tab("Settings")

        self._build_admin_dashboard_tab()
        self._build_students_tab()
        self._build_instructors_tab()
        self._build_courses_tab()
        self._build_admin_reports_tab()
        self._build_admin_settings_tab()

    def _build_instructor_workspace(self) -> None:
        self.instructor_overview_tab = self._add_tab("Overview")
        self.instructor_attendance_tab = self._add_tab("Course Attendance")
        self.instructor_reports_tab = self._add_tab("Course Reports")
        self.instructor_profile_tab = self._add_tab("Profile")

        self._build_instructor_overview_tab()
        self._build_instructor_attendance_tab()
        self._build_instructor_reports_tab()
        self._build_instructor_profile_tab()

    def _build_admin_dashboard_tab(self) -> None:
        content_frame = ttk.Frame(self.admin_dashboard_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(1, weight=1)
        content_frame.columnconfigure(0, weight=1)

        self._build_card_row(
            content_frame,
            [
                ("Students", self.dashboard_students_var),
                ("Instructors", self.dashboard_instructors_var),
                ("Courses", self.dashboard_courses_var),
                ("Enrollments", self.dashboard_enrollments_var),
                ("Today's Marks", self.dashboard_today_var),
            ],
        )
        panel = ttk.LabelFrame(
            content_frame,
            text="Today's Attendance by Course",
            style="Panel.TLabelframe",
            padding=6,
        )
        panel.pack(fill="both", expand=True)
        panel.rowconfigure(0, weight=1)
        panel.columnconfigure(0, weight=1)
        snap_tf = ttk.Frame(panel)
        snap_tf.grid(row=0, column=0, sticky="nsew")
        snap_tf.rowconfigure(0, weight=1)
        snap_tf.columnconfigure(0, weight=1)
        self.admin_snapshot_tree = ttk.Treeview(
            snap_tf,
            columns=("course_code", "course_name", "instructor", "present", "absent", "total"),
            show="headings",
            height=self._tree_h,
        )
        snap_sb = ttk.Scrollbar(snap_tf, orient="vertical", command=self.admin_snapshot_tree.yview)
        self.admin_snapshot_tree.configure(yscrollcommand=snap_sb.set)
        for col, title, w, stretch, anchor in [
            ("course_code", "Code",       90,  False, "center"),
            ("course_name", "Course",     160, True,  "w"),
            ("instructor",  "Instructor", 160, True,  "w"),
            ("present",     "Present",    75,  False, "center"),
            ("absent",      "Absent",     75,  False, "center"),
            ("total",       "Enrolled",   75,  False, "center"),
        ]:
            self.admin_snapshot_tree.heading(col, text=title)
            self.admin_snapshot_tree.column(col, width=w, minwidth=60, stretch=stretch, anchor=anchor)
        self.admin_snapshot_tree.grid(row=0, column=0, sticky="nsew")
        snap_sb.grid(row=0, column=1, sticky="ns")

        # Workflow guide below the table
        self.admin_workflow_label = tk.Label(
            panel,
            text="Workflow: 1. Create instructors  →  2. Create courses  →  3. Register students  →  4. Enroll students  →  5. Run attendance",
            bg=SURFACE_BG, fg=TEXT_MUTED,
            font=("Segoe UI", self._font_size),
            anchor="w",
        )
        self.admin_workflow_label.grid(row=1, column=0, sticky="ew", pady=(6, 0))

    def _build_students_tab(self) -> None:
        content_frame = ttk.Frame(self.admin_students_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(1, weight=1)
        content_frame.columnconfigure(0, weight=1)
        pad = 6
        py = 3

        top = ttk.LabelFrame(content_frame, text="Register Student",
                             style="Panel.TLabelframe", padding=pad)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        top.columnconfigure(1, weight=3)
        top.columnconfigure(3, weight=2)

        fields = [
            ("Student ID", self.student_code_var),
            ("Full Name", self.student_name_var),
            ("Department", self.student_department_var),
            ("Email", self.student_email_var),
        ]
        for i, (label, var) in enumerate(fields):
            ttk.Label(top, text=label).grid(row=i, column=0, sticky="w", pady=py, padx=(0, 6))
            ttk.Entry(top, textvariable=var).grid(row=i, column=1, sticky="ew", padx=(0, 12), pady=py)

        ttk.Label(top, text="Camera").grid(row=0, column=2, sticky="w", pady=py, padx=(0, 6))
        self.student_camera_combo = ttk.Combobox(top, textvariable=self.student_camera_var, state="readonly")
        self.student_camera_combo.grid(row=0, column=3, sticky="ew", pady=py)
        ttk.Button(top, text="Refresh Cameras", command=self.refresh_cameras).grid(
            row=1, column=2, columnspan=2, sticky="ew", pady=py)
        self.student_button = ttk.Button(top, text="Capture Face & Register", command=self.save_student)
        self.student_button.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(pad, 0))
        self.student_cancel_button = ttk.Button(top, text="Cancel Edit", command=self._clear_student_form)
        self.student_cancel_button.grid(row=4, column=3, sticky="ew", pady=(pad, 0), padx=(4, 0))
        self.student_cancel_button.grid_remove()
        tk.Label(top, textvariable=self.student_edit_label_var, bg=SURFACE_BG,
                 fg="#B45309", font=("Segoe UI", self._font_size, "italic")).grid(
            row=5, column=0, columnspan=4, sticky="w", pady=(2, 0))

        table_panel = ttk.LabelFrame(content_frame, text="Registered Students",
                                     style="Panel.TLabelframe", padding=pad)
        table_panel.grid(row=1, column=0, sticky="nsew")
        table_panel.rowconfigure(1, weight=1)
        table_panel.columnconfigure(0, weight=1)

        search_frame = ttk.Frame(table_panel)
        search_frame.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(search_frame, text="Search:").pack(side="left")
        self.student_search_var = tk.StringVar()
        se = ttk.Entry(search_frame, textvariable=self.student_search_var)
        se.pack(side="left", fill="x", expand=True, padx=(4, 4))
        se.bind("<KeyRelease>", lambda e: self._filter_students())
        ttk.Button(search_frame, text="Clear", command=self._clear_student_search).pack(side="left")

        columns = ("student_code", "full_name", "department", "email")
        tree_frame = ttk.Frame(table_panel)
        tree_frame.grid(row=1, column=0, sticky="nsew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        self.student_tree = ttk.Treeview(tree_frame, columns=columns, show="headings",
                                         height=self._tree_h, selectmode="browse")
        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.student_tree.yview)
        self.student_tree.configure(yscrollcommand=sb.set)
        for col, title, stretch in [
            ("student_code", "Student ID", False),
            ("full_name", "Full Name", True),
            ("department", "Department", True),
            ("email", "Email", True),
        ]:
            self.student_tree.heading(col, text=title,
                                      command=lambda c=col: self._sort_treeview(self.student_tree, c, False))
            self.student_tree.column(col, stretch=stretch,
                                     anchor="center" if col == "student_code" else "w", minwidth=80)
        self.student_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self._bind_selectable_tree(self.student_tree)
        self.student_tree.bind("<Double-1>", lambda _e: self.edit_student())

        af = ttk.Frame(table_panel)
        af.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(af, text="Edit Selected", command=self.edit_student).pack(side="left", padx=(0, 4))
        ttk.Button(af, text="Delete Selected", command=self.delete_student).pack(side="left", padx=(0, 4))
        ttk.Button(af, text="View History", command=self.view_student_history).pack(side="left")

    def _build_instructors_tab(self) -> None:
        content_frame = ttk.Frame(self.admin_instructors_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(1, weight=1)
        content_frame.columnconfigure(0, weight=1)
        pad = 6
        py = 3

        top = ttk.LabelFrame(content_frame, text="Add Instructor",
                             style="Panel.TLabelframe", padding=pad)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        top.columnconfigure(1, weight=1)
        for i, (label, var, show) in enumerate([
            ("Full Name", self.instructor_name_var, ""),
            ("Email", self.instructor_email_var, ""),
            ("Department", self.instructor_department_var, ""),
            ("Initial Password", self.instructor_password_var, "*"),
        ]):
            ttk.Label(top, text=label).grid(row=i, column=0, sticky="w", pady=py, padx=(0, 6))
            ttk.Entry(top, textvariable=var, show=show).grid(row=i, column=1, sticky="ew", pady=py)
        btn_frame = ttk.Frame(top)
        btn_frame.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(pad, 0))
        self.instructor_button = ttk.Button(btn_frame, text="Create Instructor", command=self.save_instructor)
        self.instructor_button.pack(side="left", fill="x", expand=True)
        self.instructor_cancel_button = ttk.Button(btn_frame, text="Cancel Edit", command=self._clear_instructor_form)
        self.instructor_cancel_button.pack(side="left", padx=(4, 0))
        self.instructor_cancel_button.pack_forget()
        ttk.Button(btn_frame, text="Refresh", command=self.refresh_instructors).pack(side="left", padx=(4, 0))
        tk.Label(top, textvariable=self.instructor_edit_label_var, bg=SURFACE_BG,
                 fg="#B45309", font=("Segoe UI", self._font_size, "italic")).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(2, 0))

        table_panel = ttk.LabelFrame(content_frame, text="Instructor Directory",
                                     style="Panel.TLabelframe", padding=pad)
        table_panel.grid(row=1, column=0, sticky="nsew")
        table_panel.rowconfigure(1, weight=1)
        table_panel.columnconfigure(0, weight=1)

        sf = ttk.Frame(table_panel)
        sf.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(sf, text="Search:").pack(side="left")
        se = ttk.Entry(sf, textvariable=self.instructor_search_var)
        se.pack(side="left", fill="x", expand=True, padx=(4, 4))
        se.bind("<KeyRelease>", lambda e: self._filter_instructors())
        ttk.Button(sf, text="Clear", command=self._clear_instructor_search).pack(side="left")

        tf = ttk.Frame(table_panel)
        tf.grid(row=1, column=0, sticky="nsew")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        columns = ("full_name", "email", "department")
        self.instructor_tree = ttk.Treeview(tf, columns=columns, show="headings", height=self._tree_h)
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.instructor_tree.yview)
        self.instructor_tree.configure(yscrollcommand=sb.set)
        for col, title in [("full_name", "Instructor"), ("email", "Email"), ("department", "Department")]:
            self.instructor_tree.heading(col, text=title,
                                         command=lambda c=col: self._sort_treeview(self.instructor_tree, c, False))
            self.instructor_tree.column(col, stretch=True, minwidth=80)
        self.instructor_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self._bind_selectable_tree(self.instructor_tree)
        self.instructor_tree.bind("<Double-1>", lambda _e: self.edit_instructor())

        af = ttk.Frame(table_panel)
        af.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(af, text="Edit Selected", command=self.edit_instructor).pack(side="left", padx=(0, 4))
        ttk.Button(af, text="Delete Selected", command=self.delete_instructor).pack(side="left")
    def _build_courses_tab(self) -> None:
        content_frame = ttk.Frame(self.admin_courses_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(1, weight=1)
        content_frame.columnconfigure(0, weight=1)
        content_frame.columnconfigure(1, weight=1)
        pad = 6
        py = 3

        # ── top forms row ──────────────────────────────────────────────
        course_panel = ttk.LabelFrame(content_frame, text="Create Course",
                                      style="Panel.TLabelframe", padding=pad)
        course_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 3), pady=(0, 4))
        course_panel.columnconfigure(1, weight=1)
        for i, (label, var) in enumerate([
            ("Course Code", self.course_code_var),
            ("Course Name", self.course_name_var),
            ("Description", self.course_description_var),
        ]):
            ttk.Label(course_panel, text=label).grid(row=i, column=0, sticky="w", pady=py, padx=(0, 6))
            ttk.Entry(course_panel, textvariable=var).grid(row=i, column=1, sticky="ew", pady=py)
        ttk.Label(course_panel, text="Instructor").grid(row=3, column=0, sticky="w", pady=py, padx=(0, 6))
        self.course_instructor_combo = ttk.Combobox(course_panel, textvariable=self.course_instructor_var, state="readonly")
        self.course_instructor_combo.grid(row=3, column=1, sticky="ew", pady=py)
        self.course_button = ttk.Button(course_panel, text="Create Course", command=self.save_course)
        self.course_button.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(pad, 0))
        self.course_cancel_button = ttk.Button(course_panel, text="Cancel Edit", command=self._clear_course_form)
        self.course_cancel_button.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(2, 0))
        self.course_cancel_button.grid_remove()
        tk.Label(course_panel, textvariable=self.course_edit_label_var, bg=SURFACE_BG,
                 fg="#B45309", font=("Segoe UI", self._font_size, "italic")).grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(2, 0))

        enrollment_panel = ttk.LabelFrame(content_frame, text="Enroll Student Into Course",
                                          style="Panel.TLabelframe", padding=pad)
        enrollment_panel.grid(row=0, column=1, sticky="nsew", padx=(3, 0), pady=(0, 4))
        enrollment_panel.columnconfigure(1, weight=1)
        ttk.Label(enrollment_panel, text="Student").grid(row=0, column=0, sticky="w", pady=py, padx=(0, 6))
        self.enrollment_student_combo = ttk.Combobox(enrollment_panel, textvariable=self.enrollment_student_var, state="readonly")
        self.enrollment_student_combo.grid(row=0, column=1, sticky="ew", pady=py)
        ttk.Label(enrollment_panel, text="Course").grid(row=1, column=0, sticky="w", pady=py, padx=(0, 6))
        self.enrollment_course_combo = ttk.Combobox(enrollment_panel, textvariable=self.enrollment_course_var, state="readonly")
        self.enrollment_course_combo.grid(row=1, column=1, sticky="ew", pady=py)
        self.enrollment_button = ttk.Button(enrollment_panel, text="Enroll Student", command=self.save_enrollment)
        self.enrollment_button.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(pad, 0))
        ttk.Button(enrollment_panel, text="View Enrolled for Course",
                   command=self.view_enrolled_for_selected_course).grid(
            row=3, column=0, columnspan=2, sticky="ew", pady=(2, 0))
        ttk.Button(enrollment_panel, text="View Enrolled for Course",
                   command=self.view_enrolled_for_selected_course).grid(
            row=3, column=0, columnspan=2, sticky="ew", pady=(4, 0))

        # ── bottom tables row ──────────────────────────────────────────
        ctp = ttk.LabelFrame(content_frame, text="Courses", style="Panel.TLabelframe", padding=pad)
        ctp.grid(row=1, column=0, sticky="nsew", padx=(0, 3))
        ctp.rowconfigure(1, weight=1)
        ctp.columnconfigure(0, weight=1)

        sf = ttk.Frame(ctp)
        sf.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(sf, text="Search:").pack(side="left")
        se = ttk.Entry(sf, textvariable=self.course_search_var)
        se.pack(side="left", fill="x", expand=True, padx=(4, 4))
        se.bind("<KeyRelease>", lambda e: self._filter_courses())
        ttk.Button(sf, text="Clear", command=self._clear_course_search).pack(side="left")

        tf = ttk.Frame(ctp)
        tf.grid(row=1, column=0, sticky="nsew")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        course_columns = ("course_code", "course_name", "instructor_name")
        self.course_tree = ttk.Treeview(tf, columns=course_columns, show="headings",
                                        height=self._tree_h, selectmode="browse")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.course_tree.yview)
        self.course_tree.configure(yscrollcommand=sb.set)
        for col, title in [("course_code", "Code"), ("course_name", "Course"), ("instructor_name", "Instructor")]:
            self.course_tree.heading(col, text=title,
                                     command=lambda c=col: self._sort_treeview(self.course_tree, c, False))
            self.course_tree.column(col, stretch=True, minwidth=60)
        self.course_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self._bind_selectable_tree(self.course_tree)
        self.course_tree.bind("<Double-1>", lambda _e: self.edit_course())

        af = ttk.Frame(ctp)
        af.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(af, text="Edit", command=self.edit_course).pack(side="left", padx=(0, 4))
        ttk.Button(af, text="Delete", command=self.delete_course).pack(side="left", padx=(0, 4))
        ttk.Button(af, text="View Enrolled", command=self.view_course_enrollments).pack(side="left")

        etp = ttk.LabelFrame(content_frame, text="Enrollments", style="Panel.TLabelframe", padding=pad)
        etp.grid(row=1, column=1, sticky="nsew", padx=(3, 0))
        etp.rowconfigure(1, weight=1)
        etp.columnconfigure(0, weight=1)

        sf2 = ttk.Frame(etp)
        sf2.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(sf2, text="Search:").pack(side="left")
        se2 = ttk.Entry(sf2, textvariable=self.enrollment_search_var)
        se2.pack(side="left", fill="x", expand=True, padx=(4, 4))
        se2.bind("<KeyRelease>", lambda e: self._filter_enrollments())
        ttk.Button(sf2, text="Clear", command=self._clear_enrollment_search).pack(side="left")

        tf2 = ttk.Frame(etp)
        tf2.grid(row=1, column=0, sticky="nsew")
        tf2.rowconfigure(0, weight=1)
        tf2.columnconfigure(0, weight=1)
        enrollment_columns = ("student_code", "full_name", "course_code", "course_name")
        self.enrollment_tree = ttk.Treeview(tf2, columns=enrollment_columns, show="headings",
                                            height=self._tree_h, selectmode="browse")
        sb2 = ttk.Scrollbar(tf2, orient="vertical", command=self.enrollment_tree.yview)
        self.enrollment_tree.configure(yscrollcommand=sb2.set)
        for col, title in [("student_code", "ID"), ("full_name", "Student"),
                           ("course_code", "Code"), ("course_name", "Course")]:
            self.enrollment_tree.heading(col, text=title,
                                         command=lambda c=col: self._sort_treeview(self.enrollment_tree, c, False))
            self.enrollment_tree.column(col, stretch=True, minwidth=60)
        self.enrollment_tree.grid(row=0, column=0, sticky="nsew")
        sb2.grid(row=0, column=1, sticky="ns")
        self._bind_selectable_tree(self.enrollment_tree)

        af2 = ttk.Frame(etp)
        af2.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(af2, text="Delete Selected", command=self.delete_enrollment).pack(side="left")

    def _build_admin_reports_tab(self) -> None:
        content_frame = ttk.Frame(self.admin_reports_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(2, weight=1)
        content_frame.columnconfigure(0, weight=1)
        pad = 6
        py = 3

        # ── filters row ────────────────────────────────────────────────
        controls = ttk.LabelFrame(content_frame, text="Attendance Filters",
                                  style="Panel.TLabelframe", padding=pad)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=2)
        controls.columnconfigure(5, weight=2)

        ttk.Label(controls, text="From").grid(row=0, column=0, sticky="w", padx=(0, 4), pady=py)
        DateEntry(controls, textvariable=self.admin_report_date_var).grid(row=0, column=1, sticky="w", padx=(0, 4), pady=py)
        ttk.Label(controls, text="To").grid(row=0, column=2, sticky="w", padx=(0, 4), pady=py)
        DateEntry(controls, textvariable=self.admin_report_date_to_var).grid(row=0, column=3, sticky="w", padx=(0, 10), pady=py)
        ttk.Label(controls, text="Course").grid(row=0, column=4, sticky="w", padx=(0, 4), pady=py)
        self.admin_report_course_combo = ttk.Combobox(controls, textvariable=self.admin_report_course_var, state="readonly")
        self.admin_report_course_combo.grid(row=0, column=5, sticky="ew", padx=(0, 10), pady=py)
        ttk.Label(controls, text="Instructor").grid(row=0, column=6, sticky="w", padx=(0, 4), pady=py)
        self.admin_report_instructor_combo = ttk.Combobox(controls, textvariable=self.admin_report_instructor_var, state="readonly")
        self.admin_report_instructor_combo.grid(row=0, column=7, sticky="ew", pady=py)

        btn_row = ttk.Frame(controls)
        btn_row.grid(row=1, column=0, columnspan=6, sticky="w", pady=(4, 0))
        ttk.Button(btn_row, text="Refresh", command=self.refresh_admin_reports).pack(side="left", padx=(0, 4))
        ttk.Button(btn_row, text="Export CSV", command=self.export_admin_report).pack(side="left", padx=(0, 4))
        ttk.Button(btn_row, text="Email Report", command=self.email_admin_report).pack(side="left")

        # ── summary cards ──────────────────────────────────────────────
        cards_frame = ttk.Frame(content_frame)
        cards_frame.grid(row=1, column=0, sticky="ew", pady=(0, 4))
        self._build_card_row(cards_frame, [
            ("Students in Scope", self.admin_report_scope_var),
            ("Present Records", self.admin_report_present_var),
            ("Absent Students", self.admin_report_absent_var),
        ])

        # ── records + absent panels ────────────────────────────────────
        tables = ttk.Frame(content_frame)
        tables.grid(row=2, column=0, sticky="nsew")
        tables.rowconfigure(0, weight=1)
        tables.columnconfigure(0, weight=3)
        tables.columnconfigure(1, weight=3)

        records_panel = ttk.LabelFrame(tables, text="Attendance Records",
                                       style="Panel.TLabelframe", padding=pad)
        records_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        records_panel.rowconfigure(0, weight=1)
        records_panel.columnconfigure(0, weight=1)

        tf = ttk.Frame(records_panel)
        tf.grid(row=0, column=0, sticky="nsew")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        columns = ("student_code", "full_name", "course_code", "course_name",
                   "instructor_name", "check_in_time", "status")
        self.admin_report_tree = ttk.Treeview(tf, columns=columns, show="headings", height=self._tree_h)
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.admin_report_tree.yview)
        hsb = ttk.Scrollbar(tf, orient="horizontal", command=self.admin_report_tree.xview)
        self.admin_report_tree.configure(yscrollcommand=sb.set, xscrollcommand=hsb.set)
        for col, title in [("student_code", "ID"), ("full_name", "Student"), ("course_code", "C.Code"),
                           ("course_name", "Course"), ("instructor_name", "Instructor"),
                           ("check_in_time", "Time"), ("status", "Status")]:
            self.admin_report_tree.heading(col, text=title)
            self.admin_report_tree.column(col, stretch=True, minwidth=50)
        self.admin_report_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self._bind_selectable_tree(self.admin_report_tree)
        rec_af = ttk.Frame(records_panel)
        rec_af.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(rec_af, text="Delete Selected Record",
                   command=self.delete_attendance_record).pack(side="left")

        absent_panel = ttk.LabelFrame(tables, text="Absent Students",
                                      style="Panel.TLabelframe", padding=pad)
        absent_panel.grid(row=0, column=1, sticky="nsew", padx=(3, 0))
        absent_panel.rowconfigure(1, weight=1)
        absent_panel.columnconfigure(0, weight=1)
        self.admin_absent_count_var = tk.StringVar(value="0 absent")
        tk.Label(absent_panel, textvariable=self.admin_absent_count_var,
                 bg=SURFACE_BG, fg=TEXT_MUTED,
                 font=("Segoe UI", self._font_size)).grid(row=0, column=0, sticky="w", pady=(0, 4))
        abs_tf = ttk.Frame(absent_panel)
        abs_tf.grid(row=1, column=0, sticky="nsew")
        abs_tf.rowconfigure(0, weight=1)
        abs_tf.columnconfigure(0, weight=1)
        self.admin_absent_list = ttk.Treeview(
            abs_tf,
            columns=("student_code", "full_name"),
            show="headings",
            height=self._tree_h,
            selectmode="browse",
        )
        self.admin_absent_list.heading("student_code", text="Student ID")
        self.admin_absent_list.heading("full_name", text="Full Name")
        self.admin_absent_list.column("student_code", stretch=True, minwidth=80, anchor="center")
        self.admin_absent_list.column("full_name", stretch=True, minwidth=100, anchor="w")
        abs_sb = ttk.Scrollbar(abs_tf, orient="vertical", command=self.admin_absent_list.yview)
        self.admin_absent_list.configure(yscrollcommand=abs_sb.set)
        self.admin_absent_list.grid(row=0, column=0, sticky="nsew")
        abs_sb.grid(row=0, column=1, sticky="ns")
        ttk.Button(absent_panel, text="Export Absent CSV",
                   command=self.export_admin_absent_report).grid(row=2, column=0, sticky="ew", pady=(4, 0))

    def _build_admin_settings_tab(self) -> None:
        content_frame = ttk.Frame(self.admin_settings_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(1, weight=1)
        content_frame.columnconfigure(0, weight=1)
        pad = 6
        py = 3

        # ── email settings (top, fixed height) ────────────────────────
        email_panel = ttk.LabelFrame(content_frame, text="Email & Notification Settings",
                                     style="Panel.TLabelframe", padding=pad)
        email_panel.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        email_panel.columnconfigure(1, weight=1)
        email_panel.columnconfigure(3, weight=1)

        # Two-column layout for email fields to save vertical space
        email_fields = [
            ("SMTP Host", self.smtp_host_var, ""),
            ("SMTP Port", self.smtp_port_var, ""),
            ("SMTP Username", self.smtp_username_var, ""),
            ("SMTP Password", self.smtp_password_var, "*"),
            ("Sender Email", self.email_sender_var, ""),
            ("Recipients", self.email_recipients_var, ""),
        ]
        for i, (label, var, mask) in enumerate(email_fields):
            col_offset = (i % 2) * 2
            row = i // 2
            ttk.Label(email_panel, text=label).grid(row=row, column=col_offset, sticky="w", pady=py, padx=(0 if col_offset == 0 else 12, 4))
            ttk.Entry(email_panel, textvariable=var, show=mask).grid(row=row, column=col_offset + 1, sticky="ew", pady=py)
        ttk.Checkbutton(email_panel, text="Auto-email daily reports after attendance sessions",
                        variable=self.auto_email_var).grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))

        # ── platform controls + password (bottom, fills remaining space)
        lower = ttk.Frame(content_frame)
        lower.grid(row=1, column=0, sticky="nsew")
        lower.rowconfigure(0, weight=1)
        lower.columnconfigure(0, weight=1)
        lower.columnconfigure(1, weight=1)

        controls_panel = ttk.LabelFrame(lower, text="Platform Controls",
                                        style="Panel.TLabelframe", padding=pad)
        controls_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        controls_panel.columnconfigure(1, weight=1)
        ttk.Label(controls_panel, text="Default Camera").grid(row=0, column=0, sticky="w", pady=py, padx=(0, 6))
        self.default_camera_combo = ttk.Combobox(controls_panel, textvariable=self.default_camera_var, state="readonly")
        self.default_camera_combo.grid(row=0, column=1, sticky="ew", pady=py)
        ttk.Button(controls_panel, text="Refresh Cameras", command=self.refresh_cameras).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=py)
        ttk.Checkbutton(controls_panel, text="Enable experimental mask-check overlay",
                        variable=self.mask_detection_var).grid(row=2, column=0, columnspan=2, sticky="w", pady=py)
        ttk.Label(controls_panel, text="Face Tolerance (0.0–1.0)").grid(row=3, column=0, sticky="w", pady=py, padx=(0, 6))
        ttk.Entry(controls_panel, textvariable=self.face_tolerance_var, width=8).grid(
            row=3, column=1, sticky="w", pady=py)
        ttk.Button(controls_panel, text="Save Settings", command=self.save_settings).grid(
            row=4, column=0, columnspan=2, sticky="ew", pady=(pad, 0))

        password_panel = ttk.LabelFrame(lower, text="Administrator Password",
                                        style="Panel.TLabelframe", padding=pad)
        password_panel.grid(row=0, column=1, sticky="nsew", padx=(3, 0))
        password_panel.columnconfigure(1, weight=1)
        ttk.Label(password_panel, text="Current Password").grid(row=0, column=0, sticky="w", pady=py, padx=(0, 6))
        ttk.Entry(password_panel, textvariable=self.admin_current_password_var, show="*").grid(
            row=0, column=1, sticky="ew", pady=py)
        ttk.Label(password_panel, text="New Password").grid(row=1, column=0, sticky="w", pady=py, padx=(0, 6))
        ttk.Entry(password_panel, textvariable=self.admin_new_password_var, show="*").grid(
            row=1, column=1, sticky="ew", pady=py)
        ttk.Button(password_panel, text="Update Admin Password", command=self.change_admin_password).grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(pad, 0))

    def _build_instructor_overview_tab(self) -> None:
        content_frame = ttk.Frame(self.instructor_overview_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(1, weight=1)
        content_frame.columnconfigure(0, weight=1)

        cards_frame = ttk.Frame(content_frame)
        cards_frame.grid(row=0, column=0, sticky="ew")
        self._build_card_row(cards_frame, [
            ("My Students", self.instructor_dashboard_students_var),
            ("My Courses", self.instructor_dashboard_courses_var),
            ("Enrollments", self.instructor_dashboard_enrollments_var),
            ("Today's Marks", self.instructor_dashboard_today_var),
        ])

        panel = ttk.LabelFrame(content_frame, text="My Courses",
                               style="Panel.TLabelframe", padding=6)
        panel.grid(row=1, column=0, sticky="nsew")
        panel.rowconfigure(0, weight=1)
        panel.columnconfigure(0, weight=1)

        tf = ttk.Frame(panel)
        tf.grid(row=0, column=0, sticky="nsew")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        columns = ("course_code", "course_name", "instructor_name")
        self.instructor_course_tree = ttk.Treeview(tf, columns=columns, show="headings", height=self._tree_h)
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.instructor_course_tree.yview)
        self.instructor_course_tree.configure(yscrollcommand=sb.set)
        for col, title in [("course_code", "Code"), ("course_name", "Course"), ("instructor_name", "Instructor")]:
            self.instructor_course_tree.heading(col, text=title)
            self.instructor_course_tree.column(col, stretch=True, minwidth=60)
        self.instructor_course_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self._bind_selectable_tree(self.instructor_course_tree)

        ov_af = ttk.Frame(panel)
        ov_af.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(ov_af, text="Start Attendance", command=self._overview_start_attendance).pack(side="left", padx=(0, 4))
        ttk.Button(ov_af, text="View Enrolled", command=self._overview_view_enrolled).pack(side="left")

    def _build_instructor_attendance_tab(self) -> None:
        content_frame = ttk.Frame(self.instructor_attendance_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(1, weight=1)
        content_frame.columnconfigure(0, weight=1)
        pad = 6
        py = 3

        controls = ttk.LabelFrame(content_frame, text="Course Attendance Session",
                                  style="Panel.TLabelframe", padding=pad)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        controls.columnconfigure(1, weight=2)
        controls.columnconfigure(3, weight=1)

        ttk.Label(controls, text="Course").grid(row=0, column=0, sticky="w", padx=(0, 4), pady=py)
        self.instructor_attendance_course_combo = ttk.Combobox(
            controls, textvariable=self.instructor_attendance_course_var, state="readonly")
        self.instructor_attendance_course_combo.grid(row=0, column=1, sticky="ew", padx=(0, 10), pady=py)
        self.instructor_attendance_course_combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_instructor_roster())
        ttk.Label(controls, text="Camera").grid(row=0, column=2, sticky="w", padx=(0, 4), pady=py)
        self.instructor_camera_combo = ttk.Combobox(
            controls, textvariable=self.instructor_attendance_camera_var, state="readonly")
        self.instructor_camera_combo.grid(row=0, column=3, sticky="ew", pady=py)

        ttk.Checkbutton(controls, text="Enable mask-check overlay",
                        variable=self.mask_detection_var).grid(row=1, column=0, columnspan=2, sticky="w", pady=py)
        ttk.Button(controls, text="Refresh Cameras", command=self.refresh_cameras).grid(
            row=1, column=2, columnspan=2, sticky="ew", pady=py)

        btn_row = ttk.Frame(controls)
        btn_row.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        ttk.Button(btn_row, text="Start Attendance Session",
                   command=self.start_instructor_attendance).pack(side="left", fill="x", expand=True)
        ttk.Button(btn_row, text="Refresh View",
                   command=self.refresh_all_views).pack(side="left", padx=(4, 0))

        tables = ttk.Frame(content_frame)
        tables.grid(row=1, column=0, sticky="nsew")
        tables.rowconfigure(0, weight=1)
        tables.columnconfigure(0, weight=2)
        tables.columnconfigure(1, weight=1)

        roster_panel = ttk.LabelFrame(tables, text="Course Roster",
                                      style="Panel.TLabelframe", padding=pad)
        roster_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        roster_panel.rowconfigure(0, weight=1)
        roster_panel.columnconfigure(0, weight=1)
        tf = ttk.Frame(roster_panel)
        tf.grid(row=0, column=0, sticky="nsew")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        roster_columns = ("student_code", "full_name", "department")
        self.instructor_roster_tree = ttk.Treeview(tf, columns=roster_columns,
                                                   show="headings", height=self._tree_h)
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.instructor_roster_tree.yview)
        self.instructor_roster_tree.configure(yscrollcommand=sb.set)
        for col, title in [("student_code", "ID"), ("full_name", "Student"), ("department", "Dept")]:
            self.instructor_roster_tree.heading(col, text=title)
            self.instructor_roster_tree.column(col, stretch=True, minwidth=60)
        self.instructor_roster_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self._bind_selectable_tree(self.instructor_roster_tree)

        roster_af = ttk.Frame(roster_panel)
        roster_af.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(roster_af, text="Mark Selected Present",
                   command=self.mark_student_present_manually).pack(side="left")

        summary_panel = ttk.LabelFrame(tables, text="Session Summary",
                                       style="Panel.TLabelframe", padding=pad)
        summary_panel.grid(row=0, column=1, sticky="nsew", padx=(3, 0))
        summary_panel.rowconfigure(0, weight=1)
        summary_panel.columnconfigure(0, weight=1)
        sum_tf = ttk.Frame(summary_panel)
        sum_tf.grid(row=0, column=0, sticky="nsew")
        sum_tf.rowconfigure(0, weight=1)
        sum_tf.columnconfigure(0, weight=1)
        self.instructor_summary_tree = ttk.Treeview(
            sum_tf,
            columns=("student_code", "full_name", "course_code", "status", "mask"),
            show="headings",
            height=self._tree_h,
        )
        sum_sb = ttk.Scrollbar(sum_tf, orient="vertical", command=self.instructor_summary_tree.yview)
        self.instructor_summary_tree.configure(yscrollcommand=sum_sb.set)
        for col, title, w in [
            ("student_code", "ID", 70),
            ("full_name", "Student", 140),
            ("course_code", "Course", 70),
            ("status", "Status", 90),
            ("mask", "Mask", 70),
        ]:
            self.instructor_summary_tree.heading(col, text=title)
            self.instructor_summary_tree.column(col, width=w, minwidth=50, stretch=(col == "full_name"))
        self.instructor_summary_tree.insert("", "end", values=("—", "Select a course and start a session.", "", "", ""))
        self.instructor_summary_tree.grid(row=0, column=0, sticky="nsew")
        sum_sb.grid(row=0, column=1, sticky="ns")

    def _build_instructor_reports_tab(self) -> None:
        content_frame = ttk.Frame(self.instructor_reports_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(2, weight=1)
        content_frame.columnconfigure(0, weight=1)
        pad = 6
        py = 3

        controls = ttk.LabelFrame(content_frame, text="Course Reports",
                                  style="Panel.TLabelframe", padding=pad)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=1)
        controls.columnconfigure(5, weight=2)

        ttk.Label(controls, text="From").grid(row=0, column=0, sticky="w", padx=(0, 4), pady=py)
        DateEntry(controls, textvariable=self.instructor_report_date_var).grid(row=0, column=1, sticky="w", padx=(0, 4), pady=py)
        ttk.Label(controls, text="To").grid(row=0, column=2, sticky="w", padx=(0, 4), pady=py)
        DateEntry(controls, textvariable=self.instructor_report_date_to_var).grid(row=0, column=3, sticky="w", padx=(0, 10), pady=py)
        ttk.Label(controls, text="Course").grid(row=0, column=4, sticky="w", padx=(0, 4), pady=py)
        self.instructor_report_course_combo = ttk.Combobox(controls, textvariable=self.instructor_report_course_var, state="readonly")
        self.instructor_report_course_combo.grid(row=0, column=5, sticky="ew", pady=py)

        btn_row = ttk.Frame(controls)
        btn_row.grid(row=1, column=0, columnspan=6, sticky="w", pady=(4, 0))
        ttk.Button(btn_row, text="Refresh", command=self.refresh_instructor_reports).pack(side="left", padx=(0, 4))
        ttk.Button(btn_row, text="Export CSV", command=self.export_instructor_report).pack(side="left", padx=(0, 4))
        ttk.Button(btn_row, text="Email Report", command=self.email_instructor_report).pack(side="left")

        cards_frame = ttk.Frame(content_frame)
        cards_frame.grid(row=1, column=0, sticky="ew", pady=(0, 4))
        self._build_card_row(cards_frame, [
            ("Students in Scope", self.instructor_report_scope_var),
            ("Present Records", self.instructor_report_present_var),
            ("Absent Students", self.instructor_report_absent_var),
        ])

        tables = ttk.Frame(content_frame)
        tables.grid(row=2, column=0, sticky="nsew")
        tables.rowconfigure(0, weight=1)
        tables.columnconfigure(0, weight=3)
        tables.columnconfigure(1, weight=3)

        records_panel = ttk.LabelFrame(tables, text="Attendance Records",
                                       style="Panel.TLabelframe", padding=pad)
        records_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        records_panel.rowconfigure(0, weight=1)
        records_panel.columnconfigure(0, weight=1)
        tf = ttk.Frame(records_panel)
        tf.grid(row=0, column=0, sticky="nsew")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        columns = ("student_code", "full_name", "course_code", "course_name", "check_in_time", "status")
        self.instructor_report_tree = ttk.Treeview(tf, columns=columns, show="headings", height=self._tree_h)
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.instructor_report_tree.yview)
        self.instructor_report_tree.configure(yscrollcommand=sb.set)
        for col, title in [("student_code", "ID"), ("full_name", "Student"), ("course_code", "C.Code"),
                           ("course_name", "Course"), ("check_in_time", "Time"), ("status", "Status")]:
            self.instructor_report_tree.heading(col, text=title)
            self.instructor_report_tree.column(col, stretch=True, minwidth=50)
        self.instructor_report_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

        absent_panel = ttk.LabelFrame(tables, text="Absent Students",
                                      style="Panel.TLabelframe", padding=pad)
        absent_panel.grid(row=0, column=1, sticky="nsew", padx=(3, 0))
        absent_panel.rowconfigure(1, weight=1)
        absent_panel.columnconfigure(0, weight=1)
        self.instructor_absent_count_var = tk.StringVar(value="0 absent")
        tk.Label(absent_panel, textvariable=self.instructor_absent_count_var,
                 bg=SURFACE_BG, fg=TEXT_MUTED,
                 font=("Segoe UI", self._font_size)).grid(row=0, column=0, sticky="w", pady=(0, 4))
        abs_tf2 = ttk.Frame(absent_panel)
        abs_tf2.grid(row=1, column=0, sticky="nsew")
        abs_tf2.rowconfigure(0, weight=1)
        abs_tf2.columnconfigure(0, weight=1)
        self.instructor_absent_list = ttk.Treeview(
            abs_tf2,
            columns=("student_code", "full_name"),
            show="headings",
            height=self._tree_h,
            selectmode="browse",
        )
        self.instructor_absent_list.heading("student_code", text="Student ID")
        self.instructor_absent_list.heading("full_name", text="Full Name")
        self.instructor_absent_list.column("student_code", stretch=True, minwidth=80, anchor="center")
        self.instructor_absent_list.column("full_name", stretch=True, minwidth=100, anchor="w")
        abs_sb = ttk.Scrollbar(abs_tf2, orient="vertical", command=self.instructor_absent_list.yview)
        self.instructor_absent_list.configure(yscrollcommand=abs_sb.set)
        self.instructor_absent_list.grid(row=0, column=0, sticky="nsew")
        abs_sb.grid(row=0, column=1, sticky="ns")
        ttk.Button(absent_panel, text="Export Absent CSV",
                   command=self.export_instructor_absent_report).grid(row=2, column=0, sticky="ew", pady=(4, 0))

    def _build_instructor_profile_tab(self) -> None:
        content_frame = ttk.Frame(self.instructor_profile_tab)
        content_frame.pack(fill="both", expand=True)
        content_frame.rowconfigure(0, weight=1)
        content_frame.columnconfigure(0, weight=1)

        profile_panel = ttk.LabelFrame(
            content_frame,
            text="Instructor Profile",
            style="Panel.TLabelframe",
            padding=8,
        )
        profile_panel.pack(fill="x")
        name = self.current_instructor.full_name if self.current_instructor else self.session.display_name
        email = self.current_instructor.email if self.current_instructor else self.session.email
        department = self.current_instructor.department if self.current_instructor else ""

        self.profile_name_var = tk.StringVar(value=name)
        self.profile_department_var = tk.StringVar(value=department)

        ttk.Label(profile_panel, text="Full Name").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(profile_panel, textvariable=self.profile_name_var, width=34).grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=3)
        ttk.Label(profile_panel, text="Email").grid(row=1, column=0, sticky="w", pady=3)
        tk.Label(profile_panel, text=email, bg=APP_BG, fg=TEXT_MUTED, font=("Segoe UI", 10)).grid(row=1, column=1, sticky="w", padx=(8, 0), pady=3)
        ttk.Label(profile_panel, text="Department").grid(row=2, column=0, sticky="w", pady=3)
        ttk.Entry(profile_panel, textvariable=self.profile_department_var, width=34).grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=3)
        ttk.Button(profile_panel, text="Save Profile", command=self.save_instructor_profile).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        profile_panel.columnconfigure(1, weight=1)

        password_panel = ttk.LabelFrame(
            content_frame,
            text="Change Password",
            style="Panel.TLabelframe",
            padding=8,
        )
        password_panel.pack(fill="x", pady=(8, 0))
        ttk.Label(password_panel, text="Current Password").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(password_panel, textvariable=self.instructor_current_password_var, show="*", width=30).grid(
            row=0, column=1, sticky="ew", padx=(8, 0), pady=3
        )
        ttk.Label(password_panel, text="New Password").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(password_panel, textvariable=self.instructor_new_password_var, show="*", width=30).grid(
            row=1, column=1, sticky="ew", padx=(8, 0), pady=3
        )
        ttk.Button(password_panel, text="Update Password", command=self.change_instructor_password).grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0)
        )
        password_panel.columnconfigure(1, weight=1)

    def refresh_admin_dashboard(self) -> None:
        stats = self.service.get_dashboard_stats()
        self.dashboard_students_var.set(str(stats.total_students))
        self.dashboard_instructors_var.set(str(stats.total_instructors))
        self.dashboard_courses_var.set(str(stats.total_courses))
        self.dashboard_enrollments_var.set(str(stats.total_enrollments))
        self.dashboard_today_var.set(str(stats.total_attendance_today))

        # Populate per-course today's attendance snapshot
        for item in self.admin_snapshot_tree.get_children():
            self.admin_snapshot_tree.delete(item)
        today = date.today().strftime(DATE_FORMAT)
        courses = self.service.list_courses()
        if not courses:
            self.admin_snapshot_tree.insert("", "end", values=("—", "No courses configured yet.", "", "", "", ""))
        else:
            for course in courses:
                summary = self.service.get_daily_summary(today, course.id, None)
                enrolled = summary.total_students
                present = len({r.student_id for r in summary.records})
                absent = max(enrolled - present, 0)
                self.admin_snapshot_tree.insert("", "end", values=(
                    course.course_code,
                    course.course_name,
                    course.instructor_name,
                    present,
                    absent,
                    enrolled,
                ))

    def refresh_students(self) -> None:
        students = self.service.list_students()
        self.student_lookup = {
            f"{student.student_code} - {student.full_name}": student.student_code
            for student in students
        }
        self._populate_students(students)
        self._refresh_enrollment_student_combo()

    def _populate_students(self, students: list) -> None:
        search_term = self.student_search_var.get().lower()
        for item in self.student_tree.get_children():
            self.student_tree.delete(item)
        for student in students:
            if search_term and search_term not in student.student_code.lower() and \
               search_term not in student.full_name.lower() and \
               search_term not in student.department.lower() and \
               search_term not in (student.email or "").lower():
                continue
            self.student_tree.insert(
                "",
                "end",
                iid=str(student.id),
                values=(student.student_code, student.full_name, student.department, student.email or "-"),
            )

    def _filter_students(self) -> None:
        students = self.service.list_students()
        self._populate_students(students)

    def _clear_student_search(self) -> None:
        self.student_search_var.set("")
        self._filter_students()

    def _refresh_enrollment_student_combo(self) -> None:
        if hasattr(self, "enrollment_student_combo"):
            labels = list(self.student_lookup.keys())
            self.enrollment_student_combo["values"] = labels
            if not labels:
                self.enrollment_student_var.set("")
            elif self.enrollment_student_var.get() not in labels:
                self.enrollment_student_var.set(labels[0])

    def refresh_instructors(self) -> None:
        instructors = self.service.list_instructors()
        self.instructor_lookup = {
            f"{instructor.full_name} ({instructor.email})": instructor.id
            for instructor in instructors
        }
        self._populate_instructors(instructors)

    def _populate_instructors(self, instructors: list) -> None:
        search_term = self.instructor_search_var.get().lower()
        for item in self.instructor_tree.get_children():
            self.instructor_tree.delete(item)
        for instructor in instructors:
            if search_term and search_term not in instructor.full_name.lower() and \
               search_term not in instructor.email.lower() and \
               search_term not in instructor.department.lower():
                continue
            self.instructor_tree.insert(
                "",
                "end",
                iid=str(instructor.id),
                values=(instructor.full_name, instructor.email, instructor.department),
            )

        labels = list(self.instructor_lookup.keys())
        if hasattr(self, "course_instructor_combo"):
            self.course_instructor_combo["values"] = labels
            if labels and self.course_instructor_var.get() not in labels:
                self.course_instructor_var.set(labels[0])

        report_labels = ["All Instructors", *labels]
        if hasattr(self, "admin_report_instructor_combo"):
            self.admin_report_instructor_combo["values"] = report_labels
            if self.admin_report_instructor_var.get() not in report_labels:
                self.admin_report_instructor_var.set("All Instructors")

    def _filter_instructors(self) -> None:
        instructors = self.service.list_instructors()
        self._populate_instructors(instructors)

    def _clear_instructor_search(self) -> None:
        self.instructor_search_var.set("")
        self._filter_instructors()

    def refresh_courses(self) -> None:
        courses = self.service.list_courses()
        self.course_lookup = {
            f"{course.course_code} - {course.course_name}": course.id for course in courses
        }
        self._populate_courses(courses)

    def _populate_courses(self, courses: list) -> None:
        search_term = self.course_search_var.get().lower()
        for item in self.course_tree.get_children():
            self.course_tree.delete(item)
        for course in courses:
            if search_term and search_term not in course.course_code.lower() and \
               search_term not in course.course_name.lower() and \
               search_term not in course.instructor_name.lower():
                continue
            self.course_tree.insert(
                "",
                "end",
                iid=str(course.id),
                values=(course.course_code, course.course_name, course.instructor_name),
            )

        course_labels = list(self.course_lookup.keys())
        if hasattr(self, "enrollment_course_combo"):
            self.enrollment_course_combo["values"] = course_labels
            if course_labels and self.enrollment_course_var.get() not in course_labels:
                self.enrollment_course_var.set(course_labels[0])

        admin_report_labels = ["All Courses", *course_labels]
        if hasattr(self, "admin_report_course_combo"):
            self.admin_report_course_combo["values"] = admin_report_labels
            if self.admin_report_course_var.get() not in admin_report_labels:
                self.admin_report_course_var.set("All Courses")

    def _filter_courses(self) -> None:
        courses = self.service.list_courses()
        self._populate_courses(courses)

    def _clear_course_search(self) -> None:
        self.course_search_var.set("")
        self._filter_courses()

    def refresh_enrollments(self) -> None:
        enrollments = self.service.list_enrollments()
        self._populate_enrollments(enrollments)

    def _populate_enrollments(self, enrollments: list) -> None:
        search_term = self.enrollment_search_var.get().lower()
        for item in self.enrollment_tree.get_children():
            self.enrollment_tree.delete(item)
        for enrollment in enrollments:
            if search_term and search_term not in enrollment.student_code.lower() and \
               search_term not in enrollment.full_name.lower() and \
               search_term not in enrollment.course_code.lower() and \
               search_term not in enrollment.course_name.lower():
                continue
            self.enrollment_tree.insert(
                "",
                "end",
                iid=str(enrollment.id),
                values=(
                    enrollment.student_code,
                    enrollment.full_name,
                    enrollment.course_code,
                    enrollment.course_name,
                ),
            )

    def _filter_enrollments(self) -> None:
        enrollments = self.service.list_enrollments()
        self._populate_enrollments(enrollments)

    def _clear_enrollment_search(self) -> None:
        self.enrollment_search_var.set("")
        self._filter_enrollments()

    def _populate_report_widgets(
        self,
        summary: DailySummary,
        tree: ttk.Treeview,
        absent_list: ttk.Treeview,
        scope_var: tk.StringVar,
        present_var: tk.StringVar,
        absent_var: tk.StringVar,
        absent_count_var: tk.StringVar | None = None,
    ) -> None:
        for item in tree.get_children():
            tree.delete(item)
        for item in absent_list.get_children():
            absent_list.delete(item)

        for record in summary.records:
            values = [record.student_code, record.full_name, record.course_code, record.course_name]
            if "instructor_name" in tree["columns"]:
                values.append(record.instructor_name)
            values.extend([record.check_in_time, record.status])
            tree.insert("", "end", iid=str(record.id), values=tuple(values))

        if summary.absentees:
            for student in summary.absentees:
                absent_list.insert("", "end", values=(student.student_code, student.full_name))
        else:
            absent_list.insert("", "end", values=("—", "No absences recorded."))

        count = len(summary.absentees)
        if absent_count_var is not None:
            absent_count_var.set(f"{count} absent student{'s' if count != 1 else ''}")

        scope_var.set(str(summary.total_students))
        present_var.set(str(summary.present_count))
        absent_var.set(str(summary.absent_count))

    def refresh_admin_reports(self) -> None:
        try:
            date_from = self._validate_date(self.admin_report_date_var.get())
            date_to = self._validate_date(self.admin_report_date_to_var.get())
        except ValueError:
            messagebox.showerror("Invalid Date", "Use the date format YYYY-MM-DD for reports.")
            return

        course_id = self._selected_lookup_id(self.course_lookup, self.admin_report_course_var.get())
        instructor_id = self._selected_lookup_id(self.instructor_lookup, self.admin_report_instructor_var.get())
        summary = self._date_range_summaries(date_from, date_to, course_id, instructor_id)
        self._populate_report_widgets(
            summary,
            self.admin_report_tree,
            self.admin_absent_list,
            self.admin_report_scope_var,
            self.admin_report_present_var,
            self.admin_report_absent_var,
            self.admin_absent_count_var,
        )
        label = date_from if date_from == date_to else f"{date_from} – {date_to}"
        self.set_status(f"Loaded admin report for {label}.")

    def refresh_instructor_dashboard(self) -> None:
        if self.session is None or self.session.user_id is None:
            return
        stats = self.service.get_dashboard_stats(self.session.user_id)
        self.instructor_dashboard_students_var.set(str(stats.total_students))
        self.instructor_dashboard_courses_var.set(str(stats.total_courses))
        self.instructor_dashboard_enrollments_var.set(str(stats.total_enrollments))
        self.instructor_dashboard_today_var.set(str(stats.total_attendance_today))

    def refresh_instructor_courses(self) -> None:
        if self.session is None or self.session.user_id is None:
            return
        courses = self.service.list_courses(self.session.user_id)
        self.my_course_lookup = {
            f"{course.course_code} - {course.course_name}": course.id for course in courses
        }

        for item in self.instructor_course_tree.get_children():
            self.instructor_course_tree.delete(item)
        for course in courses:
            self.instructor_course_tree.insert(
                "",
                "end",
                iid=str(course.id),
                values=(course.course_code, course.course_name, course.instructor_name),
            )

        labels = list(self.my_course_lookup.keys())
        self.instructor_attendance_course_combo["values"] = labels
        if labels and self.instructor_attendance_course_var.get() not in labels:
            self.instructor_attendance_course_var.set(labels[0])

        report_labels = ["All My Courses", *labels]
        self.instructor_report_course_combo["values"] = report_labels
        if self.instructor_report_course_var.get() not in report_labels:
            self.instructor_report_course_var.set("All My Courses")

    def refresh_instructor_roster(self) -> None:
        course_id = self._selected_lookup_id(
            self.my_course_lookup, self.instructor_attendance_course_var.get()
        )
        for item in self.instructor_roster_tree.get_children():
            self.instructor_roster_tree.delete(item)
        if course_id is None:
            return
        students = self.service.list_students_by_course(course_id)
        for student in students:
            self.instructor_roster_tree.insert(
                "",
                "end",
                values=(student.student_code, student.full_name, student.department),
            )

    def refresh_instructor_reports(self) -> None:
        if self.session is None or self.session.user_id is None:
            return
        try:
            date_from = self._validate_date(self.instructor_report_date_var.get())
            date_to = self._validate_date(self.instructor_report_date_to_var.get())
        except ValueError:
            messagebox.showerror("Invalid Date", "Use the date format YYYY-MM-DD for reports.")
            return

        course_id = self._selected_lookup_id(
            self.my_course_lookup, self.instructor_report_course_var.get()
        )
        summary = self._date_range_summaries(date_from, date_to, course_id, self.session.user_id)
        self._populate_report_widgets(
            summary,
            self.instructor_report_tree,
            self.instructor_absent_list,
            self.instructor_report_scope_var,
            self.instructor_report_present_var,
            self.instructor_report_absent_var,
            self.instructor_absent_count_var,
        )
        label = date_from if date_from == date_to else f"{date_from} – {date_to}"
        self.set_status(f"Loaded instructor report for {label}.")

    def save_student(self) -> None:
        if self.editing_student_id is not None:
            # Update mode
            try:
                student = self.service.update_student(
                    self.editing_student_id,
                    self.student_code_var.get(),
                    self.student_name_var.get(),
                    self.student_department_var.get(),
                    self.student_email_var.get(),
                )
                self.refresh_students()
                self.refresh_admin_dashboard()
                self._clear_student_form()
                messagebox.showinfo("Updated", f"{student.full_name} was updated successfully.")
                self.set_status(f"Updated student {student.student_code}.")
            except Exception as exc:
                messagebox.showerror("Student Update Error", str(exc))
                self.set_status("Student update did not complete.")
        else:
            # Create mode — run face capture in a background thread to keep UI responsive
            self.student_button.config(state="disabled", text="Capturing face…")
            self.set_status("Camera opening — look at the camera, press SPACE to capture, Q to cancel.")
            self.update_idletasks()

            code = self.student_code_var.get()
            name = self.student_name_var.get()
            dept = self.student_department_var.get()
            email = self.student_email_var.get()
            cam_id = self._selected_lookup_id(self.camera_lookup, self.student_camera_var.get())

            def _register():
                try:
                    student = self.service.register_student(code, name, dept, email, cam_id)
                    self.after(0, lambda: self._on_registration_done(student, None))
                except Exception as exc:
                    self.after(0, lambda: self._on_registration_done(None, exc))

            threading.Thread(target=_register, daemon=True).start()

    def _on_registration_done(self, student, error) -> None:
        self.student_button.config(state="normal", text="Capture Face & Register")
        if error:
            messagebox.showerror("Student Registration Error", str(error))
            self.set_status("Student registration did not complete.")
        else:
            self.refresh_students()
            self.refresh_admin_dashboard()
            self._clear_student_form()
            messagebox.showinfo("Student Registered", f"{student.full_name} was registered successfully.")
            self.set_status(f"Registered student {student.full_name}.")

    def _clear_student_form(self) -> None:
        self.student_code_var.set("")
        self.student_name_var.set("")
        self.student_department_var.set("")
        self.student_email_var.set("")
        self.editing_student_id = None
        self.student_edit_label_var.set("")
        self.student_cancel_button.grid_remove()
        self.student_button.config(text="Capture Face & Register", command=self.save_student)

    def edit_student(self) -> None:
        selected = self._get_selected_tree_item(self.student_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select one student row first.")
            return

        student = self.service.get_student(int(selected))
        if student is None:
            messagebox.showerror("Error", "Student record not found.")
            return

        # Populate form fields
        self.student_code_var.set(student.student_code)
        self.student_name_var.set(student.full_name)
        self.student_department_var.set(student.department)
        self.student_email_var.set(student.email)
        
        # Change button to Update mode
        self.student_button.config(text="Update Student", command=self.save_student)
        self.editing_student_id = student.id
        self.student_edit_label_var.set(f"Editing: {student.full_name}")
        self.student_cancel_button.grid()
        self.set_status(f"Editing student {student.full_name}.")

    def delete_student(self) -> None:
        selected = self._get_selected_tree_item(self.student_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select one student row first.")
            return

        if not messagebox.askyesno("Delete Student", "Delete the selected student and related data?"):
            return

        try:
            self.service.delete_student(int(selected))
            self.refresh_students()
            self.refresh_enrollments()
            self.refresh_admin_dashboard()
            messagebox.showinfo("Deleted", "Student deleted successfully.")
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _bind_selectable_tree(self, tree: ttk.Treeview) -> None:
        tree.bind("<ButtonRelease-1>", lambda event, t=tree: self._on_tree_click_release(t, event))
        tree.bind("<<TreeviewSelect>>", lambda _event, t=tree: self._sync_tree_focus_to_selection(t))

    def _on_tree_click_release(self, tree: ttk.Treeview, event) -> None:
        region = tree.identify_region(event.x, event.y)
        if region not in {"cell", "tree"}:
            return
        item = tree.identify_row(event.y)
        if item:
            tree.selection_set(item)
            tree.focus(item)

    def _sync_tree_focus_to_selection(self, tree: ttk.Treeview) -> None:
        selection = tree.selection()
        if selection:
            tree.focus(selection[0])

    def _sort_treeview(self, tree: ttk.Treeview, col: str, reverse: bool) -> None:
        """Sort treeview column."""
        selected = self._get_selected_tree_item(tree)
        rows = [(tree.set(item, col), item) for item in tree.get_children("")]
        rows.sort(reverse=reverse)
        for index, (_value, item) in enumerate(rows):
            tree.move(item, "", index)
        if selected and tree.exists(selected):
            tree.selection_set(selected)
            tree.focus(selected)
            tree.see(selected)
        tree.heading(col, command=lambda: self._sort_treeview(tree, col, not reverse))

    def create_instructor(self) -> None:
        try:
            instructor = self.service.create_instructor(
                self.instructor_name_var.get(),
                self.instructor_email_var.get(),
                self.instructor_department_var.get(),
                self.instructor_password_var.get(),
            )
        except ValueError as exc:
            messagebox.showerror("Instructor Error", str(exc))
            return

        self.instructor_name_var.set("")
        self.instructor_email_var.set("")
        self.instructor_department_var.set("")
        self.instructor_password_var.set(DEFAULT_INSTRUCTOR_PASSWORD)
        self.refresh_instructors()
        self.refresh_admin_dashboard()
        messagebox.showinfo(
            "Instructor Created",
            f"{instructor.full_name} was added.\nDefault instructor password: {DEFAULT_INSTRUCTOR_PASSWORD}",
        )
        self.set_status(f"Created instructor {instructor.full_name}.")

    def save_instructor(self) -> None:
        if self.editing_instructor_id is not None:
            # Update mode
            try:
                instructor = self.service.update_instructor(
                    self.editing_instructor_id,
                    self.instructor_name_var.get(),
                    self.instructor_email_var.get(),
                    self.instructor_department_var.get(),
                )
                self.refresh_instructors()
                self.refresh_admin_dashboard()
                self._clear_instructor_form()
                messagebox.showinfo("Updated", f"{instructor.full_name} was updated successfully.")
                self.set_status(f"Updated instructor {instructor.full_name}.")
            except Exception as exc:
                messagebox.showerror("Instructor Update Error", str(exc))
                self.set_status("Instructor update did not complete.")
        else:
            # Create mode
            try:
                instructor = self.service.create_instructor(
                    self.instructor_name_var.get(),
                    self.instructor_email_var.get(),
                    self.instructor_department_var.get(),
                    self.instructor_password_var.get(),
                )
                self.refresh_instructors()
                self.refresh_admin_dashboard()
                self._clear_instructor_form()
                messagebox.showinfo(
                    "Instructor Created",
                    f"{instructor.full_name} was added.\nDefault instructor password: {DEFAULT_INSTRUCTOR_PASSWORD}",
                )
                self.set_status(f"Created instructor {instructor.full_name}.")
            except ValueError as exc:
                messagebox.showerror("Instructor Error", str(exc))
                self.set_status("Instructor creation did not complete.")

    def _clear_instructor_form(self) -> None:
        self.instructor_name_var.set("")
        self.instructor_email_var.set("")
        self.instructor_department_var.set("")
        self.instructor_password_var.set(DEFAULT_INSTRUCTOR_PASSWORD)
        self.editing_instructor_id = None
        self.instructor_edit_label_var.set("")
        self.instructor_cancel_button.pack_forget()
        self.instructor_button.config(text="Create Instructor", command=self.save_instructor)

    def create_course(self) -> None:
        instructor_id = self._selected_lookup_id(
            self.instructor_lookup, self.course_instructor_var.get()
        )
        try:
            course = self.service.create_course(
                self.course_code_var.get(),
                self.course_name_var.get(),
                instructor_id or 0,
                self.course_description_var.get(),
            )
        except ValueError as exc:
            messagebox.showerror("Course Error", str(exc))
            return
        except Exception as exc:
            messagebox.showerror("Course Error", str(exc))
            return

        self.course_code_var.set("")
        self.course_name_var.set("")
        self.course_description_var.set("")
        self.refresh_courses()
        self.refresh_admin_dashboard()
        messagebox.showinfo("Course Created", f"{course.course_name} was created successfully.")
        self.set_status(f"Created course {course.course_code}.")

    def save_course(self) -> None:
        instructor_id = self._selected_lookup_id(
            self.instructor_lookup, self.course_instructor_var.get()
        )
        if self.editing_course_id is not None:
            # Update mode
            try:
                course = self.service.update_course(
                    self.editing_course_id,
                    self.course_code_var.get(),
                    self.course_name_var.get(),
                    instructor_id or 0,
                    self.course_description_var.get(),
                )
                self.refresh_courses()
                self.refresh_admin_dashboard()
                self._clear_course_form()
                messagebox.showinfo("Updated", f"{course.course_name} was updated successfully.")
                self.set_status(f"Updated course {course.course_code}.")
            except Exception as exc:
                messagebox.showerror("Course Update Error", str(exc))
                self.set_status("Course update did not complete.")
        else:
            # Create mode
            try:
                course = self.service.create_course(
                    self.course_code_var.get(),
                    self.course_name_var.get(),
                    instructor_id or 0,
                    self.course_description_var.get(),
                )
                self.refresh_courses()
                self.refresh_admin_dashboard()
                self._clear_course_form()
                messagebox.showinfo("Course Created", f"{course.course_name} was created successfully.")
                self.set_status(f"Created course {course.course_code}.")
            except (ValueError, Exception) as exc:
                messagebox.showerror("Course Error", str(exc))
                self.set_status("Course creation did not complete.")

    def _clear_course_form(self) -> None:
        self.course_code_var.set("")
        self.course_name_var.set("")
        self.course_description_var.set("")
        self.editing_course_id = None
        self.course_edit_label_var.set("")
        self.course_cancel_button.grid_remove()
        self.course_button.config(text="Create Course", command=self.save_course)

    def edit_instructor(self) -> None:
        selected = self._get_selected_tree_item(self.instructor_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select one instructor row first.")
            return

        instructor = self.service.get_instructor(int(selected))
        if instructor is None:
            messagebox.showerror("Error", "Instructor record not found.")
            return

        # Populate form fields
        self.instructor_name_var.set(instructor.full_name)
        self.instructor_email_var.set(instructor.email)
        self.instructor_department_var.set(instructor.department)
        
        # Change button to Update mode
        self.instructor_button.config(text="Update Instructor", command=self.save_instructor)
        self.editing_instructor_id = instructor.id
        self.instructor_edit_label_var.set(f"Editing: {instructor.full_name}")
        self.instructor_cancel_button.pack(side="left", padx=(4, 0))
        self.set_status(f"Editing instructor {instructor.full_name}.")

    def delete_instructor(self) -> None:
        selected = self._get_selected_tree_item(self.instructor_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select one instructor row first.")
            return

        if not messagebox.askyesno("Delete Instructor", "Delete the selected instructor and related data?"):
            return

        try:
            self.service.delete_instructor(int(selected))
            self.refresh_instructors()
            self.refresh_courses()
            self.refresh_admin_dashboard()
            messagebox.showinfo("Deleted", "Instructor deleted successfully.")
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def edit_course(self) -> None:
        selected = self._get_selected_tree_item(self.course_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select one course row first.")
            return

        course = self.service.get_course(int(selected))
        if course is None:
            messagebox.showerror("Error", "Course record not found.")
            return

        # Populate form fields
        self.course_code_var.set(course.course_code)
        self.course_name_var.set(course.course_name)
        self.course_description_var.set(course.description)
        # Set instructor in combo
        instructor_name = course.instructor_name if course.instructor_name else ""
        if instructor_name in self.instructor_lookup:
            self.course_instructor_var.set(instructor_name)
        
        # Change button to Update mode
        self.course_button.config(text="Update Course", command=self.save_course)
        self.editing_course_id = course.id
        self.course_edit_label_var.set(f"Editing: {course.course_name}")
        self.course_cancel_button.grid()
        self.set_status(f"Editing course {course.course_name}.")

    def delete_course(self) -> None:
        selected = self._get_selected_tree_item(self.course_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select one course row first.")
            return

        if not messagebox.askyesno("Delete Course", "Delete the selected course and related enrollments/attendance?"):
            return

        try:
            self.service.delete_course(int(selected))
            self.refresh_courses()
            self.refresh_enrollments()
            self.refresh_admin_dashboard()
            messagebox.showinfo("Deleted", "Course deleted successfully.")
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def delete_enrollment(self) -> None:
        selected = self._get_selected_tree_item(self.enrollment_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select one enrollment row first.")
            return

        if not messagebox.askyesno("Delete Enrollment", "Delete the selected enrollment? This does not delete student/course."):
            return

        try:
            self.service.delete_enrollment(int(selected))
            self.refresh_enrollments()
            self.refresh_admin_dashboard()
            messagebox.showinfo("Deleted", "Enrollment deleted successfully.")
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def save_enrollment(self) -> None:
        student_code = self.student_lookup.get(self.enrollment_student_var.get().strip(), "")
        course_id = self._selected_lookup_id(self.course_lookup, self.enrollment_course_var.get())
        try:
            enrollment = self.service.enroll_student(student_code, course_id or 0)
        except ValueError as exc:
            messagebox.showerror("Enrollment Error", str(exc))
            return
        except Exception as exc:
            messagebox.showerror("Enrollment Error", str(exc))
            return

        self.refresh_enrollments()
        self.refresh_admin_dashboard()
        messagebox.showinfo(
            "Student Enrolled",
            f"{enrollment.full_name} has been enrolled in {enrollment.course_name}.",
        )
        self.set_status(f"Enrolled {enrollment.student_code} into {enrollment.course_code}.")

    def start_instructor_attendance(self) -> None:
        if self.session is None or self.session.user_id is None:
            return
        course_id = self._selected_lookup_id(
            self.my_course_lookup, self.instructor_attendance_course_var.get()
        )
        if course_id is None:
            messagebox.showerror("Course Required", "Select one of your courses before starting attendance.")
            return

        self.set_status("Camera opening — face the camera, press Q when done.")
        for item in self.instructor_summary_tree.get_children():
            self.instructor_summary_tree.delete(item)
        self.instructor_summary_tree.insert("", "end", values=("…", "Session running — camera is open.", "", "", ""))

        cam_id = self._selected_lookup_id(self.camera_lookup, self.instructor_attendance_camera_var.get())
        mask_on = self.mask_detection_var.get()
        instructor_id = self.session.user_id
        auto_email = self.auto_email_var.get()
        today = date.today().strftime(DATE_FORMAT)

        def _run():
            try:
                outcomes = self.service.mark_course_attendance(
                    course_id=course_id,
                    instructor_id=instructor_id,
                    camera_index=cam_id,
                    enable_mask_detection=mask_on,
                )
                self.after(0, lambda: self._on_attendance_done(outcomes, course_id, instructor_id, today, auto_email, None))
            except Exception as exc:
                self.after(0, lambda: self._on_attendance_done(None, course_id, instructor_id, today, auto_email, exc))

        threading.Thread(target=_run, daemon=True).start()

    def _on_attendance_done(self, outcomes, course_id, instructor_id, today, auto_email, error) -> None:
        for item in self.instructor_summary_tree.get_children():
            self.instructor_summary_tree.delete(item)

        if error:
            messagebox.showerror("Attendance Error", str(error))
            self.set_status("Attendance session did not complete.")
            self.instructor_summary_tree.insert("", "end", values=("—", f"Session failed: {error}", "", "", ""))
            return

        email_note = ""
        if auto_email:
            try:
                recipients = self.service.send_attendance_report_email(
                    attendance_date=today,
                    course_id=course_id,
                    instructor_id=instructor_id,
                )
                email_note = "Email sent to: " + ", ".join(recipients)
            except Exception as exc:
                email_note = f"Auto-email failed: {exc}"

        if not outcomes:
            self.instructor_summary_tree.insert("", "end", values=("—", "No enrolled students were recognized.", "", "", ""))
        else:
            for outcome in outcomes:
                status = "Present" if outcome.created else "Already marked"
                self.instructor_summary_tree.insert("", "end", values=(
                    outcome.student.student_code,
                    outcome.student.full_name,
                    outcome.course.course_code,
                    status,
                    outcome.mask_status,
                ))

        if email_note:
            self.instructor_summary_tree.insert("", "end", values=("", email_note, "", "", ""))

        self.refresh_instructor_dashboard()
        self.refresh_instructor_reports()
        self.set_status("Course attendance session completed.")

    def save_settings(self) -> None:
        try:
            settings = self.service.save_app_settings(
                smtp_host=self.smtp_host_var.get(),
                smtp_port=self.smtp_port_var.get(),
                smtp_username=self.smtp_username_var.get(),
                smtp_password=self.smtp_password_var.get(),
                email_sender=self.email_sender_var.get(),
                email_recipients=self.email_recipients_var.get(),
                auto_email_reports=self.auto_email_var.get(),
                default_camera_index=self._selected_lookup_id(
                    self.camera_lookup, self.default_camera_var.get()
                )
                or 0,
                enable_mask_detection=self.mask_detection_var.get(),
                face_recognition_tolerance=self.face_tolerance_var.get(),
            )
        except ValueError as exc:
            messagebox.showerror("Settings Error", str(exc))
            return

        self.auto_email_var.set(settings.auto_email_reports)
        self.mask_detection_var.set(settings.enable_mask_detection)
        self.face_tolerance_var.set(str(settings.face_recognition_tolerance))
        self.set_status("Platform settings saved.")
        messagebox.showinfo("Settings Saved", "Platform settings were saved successfully.")

    def change_admin_password(self) -> None:
        try:
            self.service.change_admin_password(
                self.session.display_name if self.session else DEFAULT_ADMIN_USERNAME,
                self.admin_current_password_var.get(),
                self.admin_new_password_var.get(),
            )
        except ValueError as exc:
            messagebox.showerror("Password Error", str(exc))
            return

        self.admin_current_password_var.set("")
        self.admin_new_password_var.set("")
        self.set_status("Administrator password updated.")
        messagebox.showinfo("Password Updated", "Administrator password updated successfully.")

    def change_instructor_password(self) -> None:
        if self.session is None or self.session.user_id is None:
            return
        try:
            self.service.change_instructor_password(
                self.session.user_id,
                self.session.email,
                self.instructor_current_password_var.get(),
                self.instructor_new_password_var.get(),
            )
        except ValueError as exc:
            messagebox.showerror("Password Error", str(exc))
            return

        self.instructor_current_password_var.set("")
        self.instructor_new_password_var.set("")
        self.set_status("Instructor password updated.")
        messagebox.showinfo("Password Updated", "Your instructor password was updated successfully.")

    def _current_admin_report_filters(self) -> tuple[str, int | None, int | None, Course | None]:
        attendance_date = self._validate_date(self.admin_report_date_var.get())
        course_id = self._selected_lookup_id(self.course_lookup, self.admin_report_course_var.get())
        instructor_id = self._selected_lookup_id(
            self.instructor_lookup, self.admin_report_instructor_var.get()
        )
        course = self.service.database.get_course(course_id) if course_id else None
        return attendance_date, course_id, instructor_id, course

    def export_admin_report(self) -> None:
        try:
            date_from = self._validate_date(self.admin_report_date_var.get())
            date_to = self._validate_date(self.admin_report_date_to_var.get())
            course_id = self._selected_lookup_id(self.course_lookup, self.admin_report_course_var.get())
            instructor_id = self._selected_lookup_id(self.instructor_lookup, self.admin_report_instructor_var.get())
            course = self.service.database.get_course(course_id) if course_id else None
        except ValueError:
            messagebox.showerror("Invalid Date", "Use the date format YYYY-MM-DD before exporting.")
            return

        label = date_from if date_from == date_to else f"{date_from}_to_{date_to}"
        default_path = self.service.default_export_path(label, course)
        file_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv")],
            initialfile=default_path.name,
            initialdir=str(default_path.parent),
            title="Export Attendance Report",
        )
        if not file_path:
            return

        summary = self._date_range_summaries(date_from, date_to, course_id, instructor_id)
        import csv as _csv
        with open(file_path, "w", newline="", encoding="utf-8") as f:
            w = _csv.writer(f)
            w.writerow(["Student ID", "Student Name", "Course Code", "Course Name",
                        "Instructor", "Attendance Date", "Check-in Time", "Status"])
            for r in summary.records:
                w.writerow([r.student_code, r.full_name, r.course_code, r.course_name,
                            r.instructor_name, r.attendance_date, r.check_in_time, r.status])
        self.set_status("Admin report exported successfully.")

    def email_admin_report(self) -> None:
        try:
            attendance_date, course_id, instructor_id, _course = self._current_admin_report_filters()
            recipients = self.service.send_attendance_report_email(
                attendance_date, course_id, instructor_id
            )
        except Exception as exc:
            messagebox.showerror("Email Error", str(exc))
            return

        self.set_status("Admin report emailed successfully.")
        messagebox.showinfo("Email Sent", "Report sent to:\n" + "\n".join(recipients))

    def _current_instructor_report_filters(self) -> tuple[str, int | None]:
        attendance_date = self._validate_date(self.instructor_report_date_var.get())
        course_id = self._selected_lookup_id(
            self.my_course_lookup, self.instructor_report_course_var.get()
        )
        return attendance_date, course_id

    def export_instructor_report(self) -> None:
        if self.session is None or self.session.user_id is None:
            return
        try:
            date_from = self._validate_date(self.instructor_report_date_var.get())
            date_to = self._validate_date(self.instructor_report_date_to_var.get())
            course_id = self._selected_lookup_id(self.my_course_lookup, self.instructor_report_course_var.get())
            course = self.service.database.get_course(course_id) if course_id else None
        except ValueError:
            messagebox.showerror("Invalid Date", "Use the date format YYYY-MM-DD before exporting.")
            return

        label = date_from if date_from == date_to else f"{date_from}_to_{date_to}"
        default_path = self.service.default_export_path(label, course)
        file_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv")],
            initialfile=default_path.name,
            initialdir=str(default_path.parent),
            title="Export Course Attendance Report",
        )
        if not file_path:
            return

        summary = self._date_range_summaries(date_from, date_to, course_id, self.session.user_id)
        import csv as _csv
        with open(file_path, "w", newline="", encoding="utf-8") as f:
            w = _csv.writer(f)
            w.writerow(["Student ID", "Student Name", "Course Code", "Course Name",
                        "Attendance Date", "Check-in Time", "Status"])
            for r in summary.records:
                w.writerow([r.student_code, r.full_name, r.course_code, r.course_name,
                            r.attendance_date, r.check_in_time, r.status])
        self.set_status("Instructor report exported successfully.")

    def email_instructor_report(self) -> None:
        if self.session is None or self.session.user_id is None:
            return
        try:
            attendance_date, course_id = self._current_instructor_report_filters()
            recipients = self.service.send_attendance_report_email(
                attendance_date,
                course_id,
                self.session.user_id,
            )
        except Exception as exc:
            messagebox.showerror("Email Error", str(exc))
            return

        self.set_status("Instructor report emailed successfully.")
        messagebox.showinfo("Email Sent", "Report sent to:\n" + "\n".join(recipients))

    def refresh_all_views(self) -> None:
        if self.session is None:
            return
        if self.session.role == "admin":
            self.refresh_admin_dashboard()
            self.refresh_students()
            self.refresh_instructors()
            self.refresh_courses()
            self.refresh_enrollments()
            self.refresh_admin_reports()
        else:
            self.refresh_instructor_dashboard()
            self.refresh_instructor_courses()
            self.refresh_instructor_roster()
            self.refresh_instructor_reports()

    def refresh_cameras(self, preferred_index: int | None = None) -> None:
        self.camera_devices = self.service.list_available_cameras()
        if not self.camera_devices:
            self.camera_devices = [CameraDevice(index=0, label="Camera 0")]
        self.camera_lookup = {device.label: device.index for device in self.camera_devices}

        labels = list(self.camera_lookup.keys())
        preferred_label = labels[0]
        if preferred_index is not None:
            preferred_label = next(
                (device.label for device in self.camera_devices if device.index == preferred_index),
                labels[0],
            )

        for combo_name in ("student_camera_combo", "default_camera_combo", "instructor_camera_combo"):
            combo = getattr(self, combo_name, None)
            # Only update if the widget exists and is not destroyed
            if combo is not None:
                try:
                    if combo.winfo_exists():
                        combo["values"] = labels
                except Exception:
                    pass  # Widget may have been destroyed

        if not self.student_camera_var.get() or self.student_camera_var.get() not in labels:
            self.student_camera_var.set(preferred_label)
        if not self.default_camera_var.get() or self.default_camera_var.get() not in labels:
            self.default_camera_var.set(preferred_label)
        if not self.instructor_attendance_camera_var.get() or self.instructor_attendance_camera_var.get() not in labels:
            self.instructor_attendance_camera_var.set(preferred_label)

        if self.session is not None:
            self.set_status(f"Detected {len(labels)} available camera option(s).")

    def _build_card_row(self, parent, cards: list[tuple[str, tk.StringVar]]) -> None:
        row = tk.Frame(parent, bg=APP_BG)
        row.pack(fill="x", pady=(0, 4))
        for index, (title, variable) in enumerate(cards):
            card = tk.Frame(
                row,
                bg=SURFACE_BG,
                highlightbackground="#D9E3EE",
                highlightthickness=1,
            )
            card.pack(side="left", fill="both", expand=True, padx=(0 if index == 0 else 3, 0))
            tk.Label(
                card,
                text=title,
                bg=SURFACE_BG,
                fg=TEXT_MUTED,
                font=("Segoe UI", self._font_size),
            ).pack(anchor="w", padx=8, pady=(4, 1))
            tk.Label(
                card,
                textvariable=variable,
                bg=SURFACE_BG,
                fg=TEXT_PRIMARY,
                font=("Segoe UI", 13 if self._small else 15, "bold"),
            ).pack(anchor="w", padx=8, pady=(0, 4))

    def _selected_lookup_id(self, lookup: dict[str, int], selected_value: str) -> int | None:
        return lookup.get(selected_value.strip())

    def _get_selected_tree_item(self, tree: ttk.Treeview) -> str:
        selection = tree.selection()
        if selection:
            return selection[0]
        return tree.focus()

    def _validate_date(self, value: str) -> str:
        value = value.strip()
        datetime.strptime(value, DATE_FORMAT)
        return value

    def set_status(self, message: str) -> None:
        self.status_var.set(message)
        self.update_idletasks()

    def _on_escape(self, _event=None) -> None:
        """Cancel whichever edit mode is currently active."""
        if self.session is None:
            return
        if self.session.role == "admin":
            if self.editing_student_id is not None:
                self._clear_student_form()
                self.set_status("Student edit cancelled.")
            elif self.editing_instructor_id is not None:
                self._clear_instructor_form()
                self.set_status("Instructor edit cancelled.")
            elif self.editing_course_id is not None:
                self._clear_course_form()
                self.set_status("Course edit cancelled.")

    def view_course_enrollments(self) -> None:
        """Show a popup listing all students enrolled in the selected course."""
        selected = self._get_selected_tree_item(self.course_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select a course first.")
            return
        course = self.service.get_course(int(selected))
        if course is None:
            return
        students = self.service.list_students_by_course(course.id)

        win = tk.Toplevel(self)
        win.title(f"Enrolled Students — {course.course_code}: {course.course_name}")
        win.geometry("560x420")
        win.configure(bg=APP_BG)
        win.grab_set()

        ttk.Label(win, text=f"{course.course_name}  ({len(students)} enrolled)",
                  font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=18, pady=(14, 6))

        frame = ttk.Frame(win, padding=(18, 0, 18, 18))
        frame.pack(fill="both", expand=True)
        cols = ("student_code", "full_name", "department", "email")
        tree = ttk.Treeview(frame, columns=cols, show="headings", height=self._tree_h + 4)
        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        for col, title, w in [("student_code", "ID", 100), ("full_name", "Name", 180),
                               ("department", "Dept", 130), ("email", "Email", 180)]:
            tree.heading(col, text=title)
            tree.column(col, width=w)
        for s in students:
            tree.insert("", "end", values=(s.student_code, s.full_name, s.department, s.email or "-"))
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        if not students:
            ttk.Label(win, text="No students enrolled yet.", foreground=TEXT_MUTED).pack(pady=10)

    def save_instructor_profile(self) -> None:
        """Save editable profile fields (name, department) for the logged-in instructor."""
        if self.session is None or self.session.user_id is None:
            return
        new_name = self.profile_name_var.get().strip()
        new_dept = self.profile_department_var.get().strip()
        if not new_name:
            messagebox.showerror("Validation", "Name cannot be empty.")
            return
        try:
            instructor = self.service.update_instructor(
                self.session.user_id,
                new_name,
                self.session.email,
                new_dept,
            )
            self.current_instructor = instructor
            self.session = self.session.__class__(
                role=self.session.role,
                user_id=self.session.user_id,
                display_name=instructor.full_name,
                email=self.session.email,
            )
            self.set_status("Profile updated successfully.")
            messagebox.showinfo("Profile Saved", "Your profile has been updated.")
        except Exception as exc:
            messagebox.showerror("Profile Error", str(exc))

    # ------------------------------------------------------------------ new methods

    def _date_range_summaries(
        self,
        date_from: str,
        date_to: str,
        course_id: int | None,
        instructor_id: int | None,
    ) -> DailySummary:
        """Merge daily summaries across a date range into one combined summary."""
        from datetime import timedelta
        d_from = datetime.strptime(date_from, DATE_FORMAT).date()
        d_to = datetime.strptime(date_to, DATE_FORMAT).date()
        if d_from > d_to:
            d_from, d_to = d_to, d_from
        all_records = []
        absentee_ids: set[int] = set()
        absentees = []
        total_students = 0
        current = d_from
        while current <= d_to:
            s = self.service.get_daily_summary(current.strftime(DATE_FORMAT), course_id, instructor_id)
            all_records.extend(s.records)
            total_students = max(total_students, s.total_students)
            for st in s.absentees:
                if st.id not in absentee_ids:
                    absentee_ids.add(st.id)
                    absentees.append(st)
            current += timedelta(days=1)
        unique_present = len({r.student_id for r in all_records})
        label = date_from if date_from == date_to else f"{date_from} – {date_to}"
        return DailySummary(
            attendance_date=label,
            total_students=total_students,
            present_count=len(all_records),
            absent_count=max(total_students - unique_present, 0),
            records=all_records,
            absentees=absentees,
        )

    def view_student_history(self) -> None:
        """Show a popup with all attendance records for the selected student."""
        selected = self._get_selected_tree_item(self.student_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select a student row first.")
            return
        student = self.service.get_student(int(selected))
        if student is None:
            return
        records = [r for r in self.service.get_attendance_records() if r.student_id == student.id]

        # Compute per-course attendance percentage
        from collections import defaultdict
        course_days: dict[str, set[str]] = defaultdict(set)
        course_present: dict[str, set[str]] = defaultdict(set)
        for r in records:
            course_days[r.course_code].add(r.attendance_date)
            if r.status == "Present":
                course_present[r.course_code].add(r.attendance_date)
        total_days = len({r.attendance_date for r in records})
        present_days = len({r.attendance_date for r in records if r.status == "Present"})
        pct = f"{present_days}/{total_days} days present" if total_days else "No records"

        win = tk.Toplevel(self)
        win.title(f"Attendance History — {student.full_name} ({student.student_code})")
        win.geometry("680x440")
        win.configure(bg=SURFACE_BG)

        hdr = ttk.Frame(win)
        hdr.pack(fill="x", padx=12, pady=(10, 4))
        ttk.Label(hdr, text=f"{len(records)} record(s)  •  {pct}", foreground=TEXT_MUTED).pack(side="left")

        tf = ttk.Frame(win)
        tf.pack(fill="both", expand=True, padx=12, pady=(0, 4))
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        tree = ttk.Treeview(
            tf,
            columns=("date", "course_code", "course_name", "check_in_time", "status"),
            show="headings",
        )
        sb = ttk.Scrollbar(tf, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        for col, title, w, stretch in [
            ("date", "Date", 90, False),
            ("course_code", "Code", 70, False),
            ("course_name", "Course", 180, True),
            ("check_in_time", "Time", 70, False),
            ("status", "Status", 70, False),
        ]:
            tree.heading(col, text=title)
            tree.column(col, width=w, minwidth=50, stretch=stretch)
        for r in sorted(records, key=lambda x: (x.attendance_date, x.check_in_time), reverse=True):
            tree.insert("", "end", values=(r.attendance_date, r.course_code, r.course_name, r.check_in_time, r.status))
        if not records:
            tree.insert("", "end", values=("—", "—", "No attendance records found.", "—", "—"))
        tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        ttk.Button(win, text="Close", command=win.destroy).pack(pady=(0, 10))

    def view_enrolled_for_selected_course(self) -> None:
        """Show enrolled students for the course selected in the enrollment form."""
        course_id = self._selected_lookup_id(self.course_lookup, self.enrollment_course_var.get())
        if course_id is None:
            messagebox.showwarning("No Course", "Select a course from the dropdown first.")
            return
        course = self.service.get_course(course_id)
        students = self.service.list_students_by_course(course_id)
        win = tk.Toplevel(self)
        win.title(f"Enrolled — {course.course_code}: {course.course_name}" if course else "Enrolled Students")
        win.geometry("480x340")
        win.configure(bg=SURFACE_BG)
        ttk.Label(win, text=f"{len(students)} student(s) enrolled", foreground=TEXT_MUTED).pack(
            anchor="w", padx=12, pady=(10, 4))
        tf = ttk.Frame(win)
        tf.pack(fill="both", expand=True, padx=12, pady=(0, 4))
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        tree = ttk.Treeview(tf, columns=("student_code", "full_name", "department"), show="headings")
        sb = ttk.Scrollbar(tf, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        for col, title in [("student_code", "Student ID"), ("full_name", "Full Name"), ("department", "Department")]:
            tree.heading(col, text=title)
            tree.column(col, stretch=True, minwidth=80)
        for student in students:
            tree.insert("", "end", values=(student.student_code, student.full_name, student.department))
        if not students:
            tree.insert("", "end", values=("—", "No students enrolled yet.", ""))
        tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        ttk.Button(win, text="Close", command=win.destroy).pack(pady=(0, 10))

    def _overview_start_attendance(self) -> None:
        """From the overview tab, switch to attendance tab with the selected course pre-loaded."""
        selected = self._get_selected_tree_item(self.instructor_course_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select a course row first.")
            return
        course = self.service.get_course(int(selected))
        if course is None:
            return
        label = f"{course.course_code} - {course.course_name}"
        if label in self.my_course_lookup:
            self.instructor_attendance_course_var.set(label)
            self.refresh_instructor_roster()
        self.main_notebook.select(self.instructor_attendance_tab)

    def _overview_view_enrolled(self) -> None:
        """From the overview tab, show enrolled students for the selected course."""
        selected = self._get_selected_tree_item(self.instructor_course_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select a course row first.")
            return
        course = self.service.get_course(int(selected))
        if course is None:
            return
        students = self.service.list_students_by_course(int(selected))
        win = tk.Toplevel(self)
        win.title(f"Enrolled — {course.course_code}: {course.course_name}")
        win.geometry("480x340")
        win.configure(bg=SURFACE_BG)
        ttk.Label(win, text=f"{len(students)} student(s) enrolled", foreground=TEXT_MUTED).pack(
            anchor="w", padx=12, pady=(10, 4))
        tf = ttk.Frame(win)
        tf.pack(fill="both", expand=True, padx=12, pady=(0, 4))
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        tree = ttk.Treeview(tf, columns=("student_code", "full_name", "department"), show="headings")
        sb = ttk.Scrollbar(tf, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        for col, title in [("student_code", "Student ID"), ("full_name", "Full Name"), ("department", "Department")]:
            tree.heading(col, text=title)
            tree.column(col, stretch=True, minwidth=80)
        for student in students:
            tree.insert("", "end", values=(student.student_code, student.full_name, student.department))
        if not students:
            tree.insert("", "end", values=("—", "No students enrolled yet.", ""))
        tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        ttk.Button(win, text="Close", command=win.destroy).pack(pady=(0, 10))

    def mark_student_present_manually(self) -> None:
        """Manually mark the selected roster student as present for today."""
        if self.session is None or self.session.user_id is None:
            return
        selected = self._get_selected_tree_item(self.instructor_roster_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select a student from the roster first.")
            return
        course_id = self._selected_lookup_id(
            self.my_course_lookup, self.instructor_attendance_course_var.get()
        )
        if course_id is None:
            messagebox.showerror("No Course", "Select a course before marking attendance.")
            return
        # Get student by code (iid is student_code value from roster)
        student_code = self.instructor_roster_tree.item(selected, "values")[0]
        student = self.service.database.get_student_by_code(student_code)
        if student is None:
            messagebox.showerror("Error", "Student record not found.")
            return
        created = self.service.database.mark_attendance(
            student.id, course_id, self.session.user_id
        )
        if created:
            # Add to summary tree
            for item in self.instructor_summary_tree.get_children():
                if self.instructor_summary_tree.item(item, "values")[0] == "…":
                    self.instructor_summary_tree.delete(item)
            self.instructor_summary_tree.insert("", "end", values=(
                student.student_code, student.full_name,
                self.instructor_attendance_course_var.get().split(" - ")[0],
                "Present (manual)", "—",
            ))
            self.refresh_instructor_dashboard()
            self.set_status(f"Manually marked {student.full_name} as present.")
            messagebox.showinfo("Marked Present", f"{student.full_name} marked present for today.")
        else:
            messagebox.showinfo("Already Marked", f"{student.full_name} is already marked present today.")

    def delete_attendance_record(self) -> None:
        """Delete the selected attendance record from the admin reports table."""
        selected = self._get_selected_tree_item(self.admin_report_tree)
        if not selected:
            messagebox.showwarning("No Selection", "Select an attendance record row first.")
            return
        values = self.admin_report_tree.item(selected, "values")
        student_name = values[1] if len(values) > 1 else "this record"
        if not messagebox.askyesno(
            "Delete Record",
            f"Permanently delete the attendance record for {student_name}?\nThis cannot be undone.",
        ):
            return
        try:
            self.service.delete_attendance_record(int(selected))
            self.refresh_admin_reports()
            self.refresh_admin_dashboard()
            self.set_status("Attendance record deleted.")
        except Exception as exc:
            messagebox.showerror("Delete Error", str(exc))

    def export_admin_absent_report(self) -> None:
        """Export the absent students list for the current admin report filters."""
        try:
            date_from = self._validate_date(self.admin_report_date_var.get())
            date_to = self._validate_date(self.admin_report_date_to_var.get())
        except ValueError:
            messagebox.showerror("Invalid Date", "Use YYYY-MM-DD format.")
            return
        course_id = self._selected_lookup_id(self.course_lookup, self.admin_report_course_var.get())
        instructor_id = self._selected_lookup_id(self.instructor_lookup, self.admin_report_instructor_var.get())
        summary = self._date_range_summaries(date_from, date_to, course_id, instructor_id)
        if not summary.absentees:
            messagebox.showinfo("No Data", "No absent students to export.")
            return
        label = date_from if date_from == date_to else f"{date_from}_to_{date_to}"
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialfile=f"absent_{label}.csv",
        )
        if not path:
            return
        import csv as _csv
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = _csv.writer(f)
            w.writerow(["Student ID", "Full Name", "Department", "Email"])
            for s in summary.absentees:
                w.writerow([s.student_code, s.full_name, s.department, s.email])
        messagebox.showinfo("Exported", f"Absent students exported to:\n{path}")
        self.set_status("Absent students CSV exported.")

    def export_instructor_absent_report(self) -> None:
        """Export the absent students list for the current instructor report filters."""
        if self.session is None or self.session.user_id is None:
            return
        try:
            date_from = self._validate_date(self.instructor_report_date_var.get())
            date_to = self._validate_date(self.instructor_report_date_to_var.get())
        except ValueError:
            messagebox.showerror("Invalid Date", "Use YYYY-MM-DD format.")
            return
        course_id = self._selected_lookup_id(self.my_course_lookup, self.instructor_report_course_var.get())
        summary = self._date_range_summaries(date_from, date_to, course_id, self.session.user_id)
        if not summary.absentees:
            messagebox.showinfo("No Data", "No absent students to export.")
            return
        label = date_from if date_from == date_to else f"{date_from}_to_{date_to}"
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialfile=f"absent_{label}.csv",
        )
        if not path:
            return
        import csv as _csv
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = _csv.writer(f)
            w.writerow(["Student ID", "Full Name", "Department", "Email"])
            for s in summary.absentees:
                w.writerow([s.student_code, s.full_name, s.department, s.email])
        messagebox.showinfo("Exported", f"Absent students exported to:\n{path}")
        self.set_status("Absent students CSV exported.")


def launch_app() -> None:
    ensure_directories()
    database = DatabaseManager(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
    )
    face_engine = FaceEngine()
    service = AttendanceService(database, face_engine)
    app = AttendanceApp(service)
    app.mainloop()


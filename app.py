import html
import os
import secrets
import sqlite3
from datetime import date
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from database import DatabaseManager


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")

ADMIN_USERNAME = os.environ.get("PORTAL_ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("PORTAL_ADMIN_PASS", "admin123")


class PortalContext:
    """Holds shared application state (database manager and active sessions)."""

    def __init__(self, db_path: str = "portal.db") -> None:
        self.db = DatabaseManager(db_path=db_path)
        self.sessions = {}


def render_template(filename: str, **context) -> str:
    """Load an HTML template file and substitute placeholder tokens."""
    path = os.path.join(TEMPLATE_DIR, filename)
    with open(path, "r", encoding="utf-8") as file:
        content = file.read()
    for key, value in context.items():
        content = content.replace(f"{{{{{key}}}}}", str(value))
    return content


def build_notice(message: str, category: str = "success") -> str:
    if not message:
        return ""
    safe_category = "error" if category == "error" else "success"
    return f'<div class="notice {safe_category}">{html.escape(message)}</div>'


class AttendancePortalHandler(BaseHTTPRequestHandler):
    """HTTP request handler for student login, attendance entry, and admin reports."""

    portal: PortalContext = None

    def log_message(self, format: str, *args) -> None:
        # Keep console output clean unless debugging is needed
        return

    def _get_session(self):
        cookie_header = self.headers.get("Cookie", "")
        parsed = cookies.SimpleCookie()
        parsed.load(cookie_header)
        morsel = parsed.get("portal_session")
        if not morsel:
            return None
        return self.portal.sessions.get(morsel.value)

    def _send_html(self, body: str, status: int = 200, set_cookie: str = None) -> None:
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        if set_cookie is not None:
            self.send_header("Set-Cookie", set_cookie)
        self.end_headers()
        self.wfile.write(encoded)

    def _redirect(self, location: str, set_cookie: str = None) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        if set_cookie is not None:
            self.send_header("Set-Cookie", set_cookie)
        self.end_headers()

    def _read_post_data(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        return parse_qs(raw, keep_blank_values=True)

    def _require_role(self, role: str):
        session = self._get_session()
        if not session or session.get("role") != role:
            self._redirect("/login?error=Please+sign+in+to+continue.")
            return None
        return session

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)

        if path == "/static/style.css":
            self._serve_static("style.css", "text/css; charset=utf-8")
            return

        if path == "/":
            session = self._get_session()
            if session:
                target = "/admin" if session["role"] == "admin" else "/student"
                self._redirect(target)
            else:
                self._redirect("/login")
            return

        if path == "/login":
            notice = build_notice(params.get("error", [""])[0], "error") or build_notice(
                params.get("msg", [""])[0], "success"
            )
            self._send_html(render_template("login.html", notice_html=notice))
            return

        if path == "/logout":
            cookie_header = self.headers.get("Cookie", "")
            parsed_cookie = cookies.SimpleCookie()
            parsed_cookie.load(cookie_header)
            if "portal_session" in parsed_cookie:
                self.portal.sessions.pop(parsed_cookie["portal_session"].value, None)
            self._redirect("/login?msg=Signed+out+successfully.", set_cookie="portal_session=; Path=/; Max-Age=0")
            return

        if path == "/admin":
            if not self._require_role("admin"):
                return
            self._handle_admin_dashboard(params)
            return

        if path == "/admin/students/add":
            if not self._require_role("admin"):
                return
            notice = build_notice(params.get("error", [""])[0], "error")
            self._send_html(render_template("student_form.html", notice_html=notice))
            return

        if path == "/admin/attendance":
            if not self._require_role("admin"):
                return
            self._handle_attendance_page(params)
            return

        if path == "/admin/reports":
            if not self._require_role("admin"):
                return
            self._handle_admin_reports(params)
            return

        if path == "/student":
            session = self._require_role("student")
            if not session:
                return
            self._handle_student_portal(session["student_id"])
            return

        self._send_html("<h1>404 - Page Not Found</h1>", status=404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/login":
            self._handle_login_post()
            return

        if path == "/admin/students/add":
            if not self._require_role("admin"):
                return
            self._handle_add_student_post()
            return

        if path == "/admin/students/delete":
            if not self._require_role("admin"):
                return
            self._handle_delete_student_post()
            return

        if path == "/admin/attendance":
            if not self._require_role("admin"):
                return
            self._handle_attendance_post()
            return

        self._send_html("<h1>404 - Not Found</h1>", status=404)

    def _serve_static(self, filename: str, content_type: str) -> None:
        filepath = os.path.join(STATIC_DIR, filename)
        if not os.path.isfile(filepath):
            self._send_html("Not Found", status=404)
            return
        with open(filepath, "rb") as file:
            data = file.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_login_post(self) -> None:
        form = self._read_post_data()
        role = form.get("role", ["student"])[0].strip()
        identifier = form.get("identifier", [""])[0].strip()
        password = form.get("password", [""])[0]

        if role == "admin":
            if identifier == ADMIN_USERNAME and password == ADMIN_PASSWORD:
                token = secrets.token_hex(24)
                self.portal.sessions[token] = {"role": "admin", "username": identifier}
                self._redirect("/admin", set_cookie=f"portal_session={token}; Path=/; HttpOnly")
                return
            self._send_html(
                render_template("login.html", notice_html=build_notice("Invalid admin credentials.", "error")),
                status=401,
            )
            return

        student = self.portal.db.authenticate_student(identifier, password)
        if student:
            token = secrets.token_hex(24)
            self.portal.sessions[token] = {"role": "student", "student_id": student["id"]}
            self._redirect("/student", set_cookie=f"portal_session={token}; Path=/; HttpOnly")
            return

        self._send_html(
            render_template(
                "login.html",
                notice_html=build_notice("Invalid student roll number/email or password.", "error"),
            ),
            status=401,
        )

    def _handle_admin_dashboard(self, params: dict) -> None:
        search = params.get("search", [""])[0].strip()
        stats = self.portal.db.get_overview_stats()
        students = self.portal.db.list_students(search=search)

        rows_html = []
        for s in students:
            rows_html.append(
                f"""
                <tr>
                    <td><strong>{html.escape(s['roll_no'])}</strong></td>
                    <td>{html.escape(s['name'])}</td>
                    <td>{html.escape(s['email'])}</td>
                    <td><span class="badge course">{html.escape(s['course'])}</span></td>
                    <td>
                        <form method="POST" action="/admin/students/delete" onsubmit="return confirm('Delete this student and all attendance logs?');">
                            <input type="hidden" name="student_id" value="{s['id']}" />
                            <button class="button danger" type="submit">Delete</button>
                        </form>
                    </td>
                </tr>
                """
            )
        if not rows_html:
            rows_html.append('<tr><td colspan="5" class="empty">No student records found.</td></tr>')

        notice = build_notice(params.get("msg", [""])[0], "success") or build_notice(
            params.get("error", [""])[0], "error"
        )
        clear_link = '<a class="button outline" href="/admin">Clear</a>' if search else ""

        self._send_html(
            render_template(
                "admin_dashboard.html",
                notice_html=notice,
                total_students=stats["total_students"],
                total_records=stats["total_records"],
                overall_pct=stats["overall_pct"],
                search=html.escape(search),
                clear_link=clear_link,
                student_rows="".join(rows_html),
            )
        )

    def _handle_add_student_post(self) -> None:
        form = self._read_post_data()
        roll_no = form.get("roll_no", [""])[0].strip()
        name = form.get("name", [""])[0].strip()
        email = form.get("email", [""])[0].strip()
        course = form.get("course", [""])[0].strip()
        password = form.get("password", [""])[0]

        if not roll_no or not name or not email or not course or not password:
            self._send_html(
                render_template(
                    "student_form.html",
                    notice_html=build_notice("All fields are required.", "error"),
                ),
                status=400,
            )
            return

        try:
            self.portal.db.add_student(roll_no, name, email, course, password)
        except sqlite3.IntegrityError:
            self._send_html(
                render_template(
                    "student_form.html",
                    notice_html=build_notice("Roll number or email already exists.", "error"),
                ),
                status=400,
            )
            return

        self._redirect("/admin?msg=Student+added+successfully.")

    def _handle_delete_student_post(self) -> None:
        form = self._read_post_data()
        raw_id = form.get("student_id", [""])[0].strip()
        if raw_id.isdigit():
            self.portal.db.delete_student(int(raw_id))
            self._redirect("/admin?msg=Student+deleted.")
        else:
            self._redirect("/admin?error=Invalid+student+ID.")

    def _handle_attendance_page(self, params: dict) -> None:
        students = self.portal.db.list_students()
        rows_html = []
        for s in students:
            sid = s["id"]
            rows_html.append(
                f"""
                <tr>
                    <td><strong>{html.escape(s['roll_no'])}</strong></td>
                    <td>{html.escape(s['name'])}</td>
                    <td><span class="badge course">{html.escape(s['course'])}</span></td>
                    <td>
                        <select name="status_{sid}">
                            <option value="Present">Present</option>
                            <option value="Absent">Absent</option>
                        </select>
                    </td>
                    <td>
                        <input type="text" name="remarks_{sid}" placeholder="Optional note" />
                    </td>
                </tr>
                """
            )
        if not rows_html:
            rows_html.append('<tr><td colspan="5" class="empty">Add students before marking attendance.</td></tr>')

        notice = build_notice(params.get("msg", [""])[0], "success") or build_notice(
            params.get("error", [""])[0], "error"
        )
        self._send_html(
            render_template(
                "attendance_entry.html",
                notice_html=notice,
                today=date.today().isoformat(),
                attendance_rows="".join(rows_html),
            )
        )

    def _handle_attendance_post(self) -> None:
        form = self._read_post_data()
        attendance_date = form.get("attendance_date", [""])[0].strip()
        subject = form.get("subject", [""])[0].strip()

        if not attendance_date or not subject:
            self._redirect("/admin/attendance?error=Date+and+subject+are+required.")
            return

        students = self.portal.db.list_students()
        for s in students:
            sid = s["id"]
            status = form.get(f"status_{sid}", ["Present"])[0]
            if status not in ("Present", "Absent"):
                status = "Present"
            remarks = form.get(f"remarks_{sid}", [""])[0]
            self.portal.db.mark_attendance(sid, attendance_date, subject, status, remarks)

        self._redirect("/admin/attendance?msg=Attendance+saved+successfully.")

    def _handle_admin_reports(self, params: dict) -> None:
        search = params.get("search", [""])[0].strip()
        course = params.get("course", [""])[0].strip()
        courses = self.portal.db.get_courses()
        summary = self.portal.db.get_attendance_summary_report(course_filter=course, search=search)
        logs = self.portal.db.get_recent_attendance_logs(limit=25)

        course_options = []
        for c in courses:
            selected = 'selected="selected"' if c == course else ""
            course_options.append(f'<option value="{html.escape(c)}" {selected}>{html.escape(c)}</option>')

        summary_rows = []
        for row in summary:
            summary_rows.append(
                f"""
                <tr>
                    <td><strong>{html.escape(row['roll_no'])}</strong></td>
                    <td>{html.escape(row['name'])}</td>
                    <td><span class="badge course">{html.escape(row['course'])}</span></td>
                    <td>{row['total_classes']}</td>
                    <td>{row['present_count']}</td>
                    <td>{row['absent_count']}</td>
                    <td><strong>{row['attendance_pct']}%</strong></td>
                </tr>
                """
            )
        if not summary_rows:
            summary_rows.append('<tr><td colspan="7" class="empty">No matching attendance summary found.</td></tr>')

        log_rows = []
        for entry in logs:
            badge_cls = "present" if entry["status"] == "Present" else "absent"
            log_rows.append(
                f"""
                <tr>
                    <td>{html.escape(entry['attendance_date'])}</td>
                    <td>{html.escape(entry['roll_no'])}</td>
                    <td>{html.escape(entry['name'])}</td>
                    <td>{html.escape(entry['subject'])}</td>
                    <td><span class="badge {badge_cls}">{html.escape(entry['status'])}</span></td>
                    <td>{html.escape(entry['remarks'] or '—')}</td>
                </tr>
                """
            )
        if not log_rows:
            log_rows.append('<tr><td colspan="6" class="empty">No attendance entries recorded yet.</td></tr>')

        clear_link = '<a class="button outline" href="/admin/reports">Clear</a>' if (search or course) else ""

        self._send_html(
            render_template(
                "admin_reports.html",
                search=html.escape(search),
                course_options="".join(course_options),
                clear_link=clear_link,
                summary_rows="".join(summary_rows),
                log_rows="".join(log_rows),
            )
        )

    def _handle_student_portal(self, student_id: int) -> None:
        student, summary, logs = self.portal.db.get_student_portal_data(student_id)
        if not student:
            self._redirect("/logout")
            return

        log_rows = []
        for entry in logs:
            badge_cls = "present" if entry["status"] == "Present" else "absent"
            log_rows.append(
                f"""
                <tr>
                    <td>{html.escape(entry['attendance_date'])}</td>
                    <td>{html.escape(entry['subject'])}</td>
                    <td><span class="badge {badge_cls}">{html.escape(entry['status'])}</span></td>
                    <td>{html.escape(entry['remarks'] or '—')}</td>
                </tr>
                """
            )
        if not log_rows:
            log_rows.append('<tr><td colspan="4" class="empty">No attendance records found yet.</td></tr>')

        self._send_html(
            render_template(
                "student_portal.html",
                student_name=html.escape(student["name"]),
                roll_no=html.escape(student["roll_no"]),
                course=html.escape(student["course"]),
                email=html.escape(student["email"]),
                total_classes=summary["total_classes"],
                present_count=summary["present_count"],
                absent_count=summary["absent_count"],
                attendance_pct=summary["attendance_pct"],
                log_rows="".join(log_rows),
            )
        )


def create_server(host: str = "127.0.0.1", port: int = 5000, db_path: str = "portal.db") -> ThreadingHTTPServer:
    """Create and configure the HTTP server with an initialized DatabaseManager."""
    context = PortalContext(db_path=db_path)

    class BoundHandler(AttendancePortalHandler):
        portal = context

    return ThreadingHTTPServer((host, port), BoundHandler)


if __name__ == "__main__":
    server = create_server(host="127.0.0.1", port=5000, db_path=os.path.join(BASE_DIR, "portal.db"))
    print("Student Attendance & Portal Management System running at http://127.0.0.1:5000")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()

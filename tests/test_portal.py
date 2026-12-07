import io
import os
import sys
import tempfile
import unittest
from http.cookies import SimpleCookie
from urllib.parse import urlencode

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import AttendancePortalHandler, PortalContext
from database import DatabaseManager


class _FakeRequest:
    """In-memory request stream for testing BaseHTTPRequestHandler without TCP sockets."""

    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        return self._rfile if "r" in mode else self._wfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)

    def close(self) -> None:
        return


def dispatch_http(portal_ctx: PortalContext, method: str, path: str, body: dict = None, cookie_header: str = ""):
    encoded_body = urlencode(body).encode("utf-8") if body else b""
    headers = [
        f"{method} {path} HTTP/1.1",
        "Host: 127.0.0.1:5000",
    ]
    if cookie_header:
        headers.append(f"Cookie: {cookie_header}")
    if encoded_body:
        headers.append("Content-Type: application/x-www-form-urlencoded")
        headers.append(f"Content-Length: {len(encoded_body)}")
    raw = ("\r\n".join(headers) + "\r\n\r\n").encode("utf-8") + encoded_body

    fake_sock = _FakeRequest(raw)

    class TestHandler(AttendancePortalHandler):
        portal = portal_ctx

    TestHandler(fake_sock, ("127.0.0.1", 0), None)
    raw_resp = fake_sock._wfile.getvalue().decode("utf-8", errors="replace")
    head, _, resp_body = raw_resp.partition("\r\n\r\n")
    status_line = head.splitlines()[0]
    status_code = int(status_line.split(" ")[1])

    resp_headers = {}
    for line in head.splitlines()[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            resp_headers[k.strip().lower()] = v.strip()

    return status_code, resp_headers, resp_body


class TestDatabaseManager(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_portal.db")
        self.db = DatabaseManager(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_seed_data_and_student_auth(self):
        students = self.db.list_students()
        self.assertEqual(len(students), 3)
        authed = self.db.authenticate_student("BCA202601", "student123")
        self.assertIsNotNone(authed)
        self.assertEqual(authed["name"], "Ragul S")
        self.assertIsNone(self.db.authenticate_student("BCA202601", "wrongpass"))

    def test_mark_attendance_and_sql_summary_report(self):
        self.db.add_student("BCA202604", "Deepak V", "deepak@example.com", "BCA", "pass123")
        students = self.db.list_students(search="BCA202604")
        self.assertEqual(len(students), 1)
        sid = students[0]["id"]

        self.db.mark_attendance(sid, "2026-12-07", "SQL Lab", "Present", "Completed joins")
        self.db.mark_attendance(sid, "2026-12-06", "Python OOP", "Absent", "Leave")
        self.db.mark_attendance(sid, "2026-12-06", "Python OOP", "Present", "Updated")

        report = self.db.get_attendance_summary_report(search="BCA202604")
        self.assertEqual(len(report), 1)
        self.assertEqual(report[0]["total_classes"], 2)
        self.assertEqual(report[0]["present_count"], 2)
        self.assertEqual(report[0]["absent_count"], 0)
        self.assertEqual(report[0]["attendance_pct"], 100.0)


class TestPortalHTTPFlows(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "http_portal.db")
        self.portal = PortalContext(db_path=self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _extract_cookie(self, headers: dict) -> str:
        cookie = SimpleCookie()
        cookie.load(headers.get("set-cookie", ""))
        return f"portal_session={cookie['portal_session'].value}"

    def test_student_login_and_portal_view(self):
        status, headers, _ = dispatch_http(
            self.portal,
            "POST",
            "/login",
            {"role": "student", "identifier": "BCA202601", "password": "student123"},
        )
        self.assertEqual(status, 303)
        self.assertEqual(headers["location"], "/student")

        cookie_header = self._extract_cookie(headers)
        status, _, body = dispatch_http(self.portal, "GET", "/student", cookie_header=cookie_header)
        self.assertEqual(status, 200)
        self.assertIn("Welcome, Ragul S", body)
        self.assertIn("My Attendance History", body)

    def test_admin_add_attendance_and_reports_flow(self):
        status, headers, _ = dispatch_http(
            self.portal,
            "POST",
            "/login",
            {"role": "admin", "identifier": "admin", "password": "admin123"},
        )
        self.assertEqual(status, 303)
        cookie_header = self._extract_cookie(headers)

        # Add a student
        status, headers, _ = dispatch_http(
            self.portal,
            "POST",
            "/admin/students/add",
            {
                "roll_no": "BCA202609",
                "name": "Meena S",
                "email": "meena@example.com",
                "course": "BCA",
                "password": "student123",
            },
            cookie_header=cookie_header,
        )
        self.assertEqual(status, 303)

        # Mark attendance for the newly added student
        meena = self.portal.db.list_students(search="BCA202609")[0]
        status, _, _ = dispatch_http(
            self.portal,
            "POST",
            "/admin/attendance",
            {
                "attendance_date": "2026-12-07",
                "subject": "Python OOP",
                f"status_{meena['id']}": "Present",
                f"remarks_{meena['id']}": "Verified",
            },
            cookie_header=cookie_header,
        )
        self.assertEqual(status, 303)

        # Check admin reports
        status, _, report_body = dispatch_http(
            self.portal, "GET", "/admin/reports?course=BCA", cookie_header=cookie_header
        )
        self.assertEqual(status, 200)
        self.assertIn("Admin Attendance Reports", report_body)
        self.assertIn("Meena S", report_body)
        self.assertIn("100.0%", report_body)


if __name__ == "__main__":
    unittest.main()

from contextlib import contextmanager
from datetime import date, timedelta
import hashlib
import os
import sqlite3


def hash_password(password: str) -> str:
    """Return a SHA-256 hex digest for storing demo portal passwords."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


class DatabaseManager:
    """Manages SQLite connections, schema setup, and SQL queries for the portal."""

    def __init__(self, db_path: str = "portal.db") -> None:
        self.db_path = db_path
        self.init_db()

    @contextmanager
    def get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """Create relational tables and seed sample records if the database is empty."""
        with self.get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS students (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    roll_no TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    course TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS attendance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id INTEGER NOT NULL,
                    attendance_date TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('Present', 'Absent')),
                    remarks TEXT DEFAULT '',
                    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
                    UNIQUE (student_id, attendance_date, subject)
                )
                """
            )

            existing = conn.execute("SELECT COUNT(*) AS total FROM students").fetchone()["total"]
            if existing == 0:
                self._seed_sample_data(conn)

    def _seed_sample_data(self, conn: sqlite3.Connection) -> None:
        sample_students = [
            ("BCA202601", "Ragul S", "ragulap.it@gmail.com", "BCA", hash_password("student123")),
            ("BCA202602", "Karthik R", "karthik.r@example.com", "BCA", hash_password("student123")),
            ("BCA202603", "Priya M", "priya.m@example.com", "B.Sc CS", hash_password("student123")),
        ]
        conn.executemany(
            """
            INSERT INTO students (roll_no, name, email, course, password_hash)
            VALUES (?, ?, ?, ?, ?)
            """,
            sample_students,
        )

        students = conn.execute("SELECT id, roll_no FROM students ORDER BY id").fetchall()
        today = date.today()
        sample_attendance = []
        subjects = ["Python Programming", "Database Management Systems", "Web Technologies"]
        for offset, subject in enumerate(subjects):
            day_str = (today - timedelta(days=offset)).isoformat()
            for idx, student in enumerate(students):
                status = "Absent" if (offset == 1 and idx == 1) else "Present"
                remarks = "Medical leave" if status == "Absent" else "On time"
                sample_attendance.append((student["id"], day_str, subject, status, remarks))

        conn.executemany(
            """
            INSERT INTO attendance (student_id, attendance_date, subject, status, remarks)
            VALUES (?, ?, ?, ?, ?)
            """,
            sample_attendance,
        )

    def authenticate_student(self, identifier: str, password: str):
        """Authenticate a student by roll number or email."""
        pwd_hash = hash_password(password)
        with self.get_connection() as conn:
            return conn.execute(
                """
                SELECT id, roll_no, name, email, course
                FROM students
                WHERE (LOWER(roll_no) = LOWER(?) OR LOWER(email) = LOWER(?))
                  AND password_hash = ?
                """,
                (identifier.strip(), identifier.strip(), pwd_hash),
            ).fetchone()

    def add_student(self, roll_no: str, name: str, email: str, course: str, password: str) -> None:
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO students (roll_no, name, email, course, password_hash)
                VALUES (?, ?, ?, ?, ?)
                """,
                (roll_no.strip().upper(), name.strip(), email.strip(), course.strip(), hash_password(password)),
            )

    def delete_student(self, student_id: int) -> None:
        with self.get_connection() as conn:
            conn.execute("DELETE FROM students WHERE id = ?", (student_id,))

    def list_students(self, search: str = ""):
        with self.get_connection() as conn:
            if search.strip():
                term = f"%{search.strip()}%"
                return conn.execute(
                    """
                    SELECT id, roll_no, name, email, course, created_at
                    FROM students
                    WHERE roll_no LIKE ? OR name LIKE ? OR email LIKE ? OR course LIKE ?
                    ORDER BY roll_no ASC
                    """,
                    (term, term, term, term),
                ).fetchall()
            return conn.execute(
                """
                SELECT id, roll_no, name, email, course, created_at
                FROM students
                ORDER BY roll_no ASC
                """
            ).fetchall()

    def mark_attendance(
        self, student_id: int, attendance_date: str, subject: str, status: str, remarks: str = ""
    ) -> None:
        """Insert or update an attendance record for a student on a given date and subject."""
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO attendance (student_id, attendance_date, subject, status, remarks)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(student_id, attendance_date, subject)
                DO UPDATE SET status = excluded.status, remarks = excluded.remarks
                """,
                (student_id, attendance_date, subject.strip(), status, remarks.strip()),
            )

    def get_attendance_summary_report(self, course_filter: str = "", search: str = ""):
        """Return aggregated attendance statistics per student using SQL JOIN and GROUP BY."""
        conditions = []
        params = []
        if course_filter.strip():
            conditions.append("s.course = ?")
            params.append(course_filter.strip())
        if search.strip():
            term = f"%{search.strip()}%"
            conditions.append("(s.roll_no LIKE ? OR s.name LIKE ?)")
            params.extend([term, term])

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT
                s.id,
                s.roll_no,
                s.name,
                s.course,
                COUNT(a.id) AS total_classes,
                COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) AS present_count,
                COALESCE(SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END), 0) AS absent_count,
                CASE
                    WHEN COUNT(a.id) = 0 THEN 0.0
                    ELSE ROUND(
                        100.0 * SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) / COUNT(a.id),
                        1
                    )
                END AS attendance_pct
            FROM students s
            LEFT JOIN attendance a ON s.id = a.student_id
            {where_clause}
            GROUP BY s.id, s.roll_no, s.name, s.course
            ORDER BY s.roll_no ASC
        """
        with self.get_connection() as conn:
            return conn.execute(query, params).fetchall()

    def get_recent_attendance_logs(self, limit: int = 30):
        """Return recent attendance entries joined with student metadata."""
        with self.get_connection() as conn:
            return conn.execute(
                """
                SELECT
                    a.id,
                    a.attendance_date,
                    a.subject,
                    a.status,
                    a.remarks,
                    s.roll_no,
                    s.name,
                    s.course
                FROM attendance a
                INNER JOIN students s ON s.id = a.student_id
                ORDER BY a.attendance_date DESC, s.roll_no ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

    def get_student_portal_data(self, student_id: int):
        """Return a single student's profile, attendance summary, and detailed logs."""
        with self.get_connection() as conn:
            student = conn.execute(
                "SELECT id, roll_no, name, email, course FROM students WHERE id = ?",
                (student_id,),
            ).fetchone()
            summary = conn.execute(
                """
                SELECT
                    COUNT(id) AS total_classes,
                    COALESCE(SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END), 0) AS present_count,
                    COALESCE(SUM(CASE WHEN status = 'Absent' THEN 1 ELSE 0 END), 0) AS absent_count,
                    CASE
                        WHEN COUNT(id) = 0 THEN 0.0
                        ELSE ROUND(100.0 * SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) / COUNT(id), 1)
                    END AS attendance_pct
                FROM attendance
                WHERE student_id = ?
                """,
                (student_id,),
            ).fetchone()
            logs = conn.execute(
                """
                SELECT attendance_date, subject, status, remarks
                FROM attendance
                WHERE student_id = ?
                ORDER BY attendance_date DESC, id DESC
                """,
                (student_id,),
            ).fetchall()
            return student, summary, logs

    def get_courses(self):
        with self.get_connection() as conn:
            rows = conn.execute("SELECT DISTINCT course FROM students ORDER BY course ASC").fetchall()
            return [row["course"] for row in rows]

    def get_overview_stats(self):
        with self.get_connection() as conn:
            row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM students) AS total_students,
                    (SELECT COUNT(*) FROM attendance) AS total_records,
                    (
                        SELECT CASE
                            WHEN COUNT(*) = 0 THEN 0.0
                            ELSE ROUND(100.0 * SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) / COUNT(*), 1)
                        END
                        FROM attendance
                    ) AS overall_pct
                """
            ).fetchone()
            return row

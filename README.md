# Student Attendance & Portal Management System

An academic web application built with **Python (OOP)**, **SQLite (SQL)**, **HTML5**, and **CSS3** featuring role-based **Student & Admin Login**, **Attendance Entry**, and **SQL-Aggregated Admin Reports**.

## Features
- **Role-Based Login Portal:** Separate login flows for **Students** (view personal attendance stats and history) and **Admins** (manage students, mark attendance, and inspect reports).
- **Relational SQLite Database (`database.py`):**
  - `students` and `attendance` tables linked via `FOREIGN KEY` with `ON DELETE CASCADE`.
  - SQL `JOIN`, `GROUP BY`, `COUNT`, `SUM(CASE WHEN ...)`, and `ON CONFLICT DO UPDATE` (upsert) queries.
- **Attendance Entry & Tracking:** Record or update daily subject-wise attendance (`Present` / `Absent`) with remarks.
- **Admin Reports:** Aggregated per-student attendance percentages, total classes, present/absent counts, course filter, and recent attendance logs.
- **Zero External Dependencies:** Runs directly with Python 3 standard library (`http.server`, `sqlite3`, `html`, `hashlib`, `unittest`).

## Project Structure
```text
Student_Attendance_Portal_Management_System/
├── app.py                  # HTTP server, routing, sessions, and HTML rendering
├── database.py             # OOP DatabaseManager, SQLite schema, and SQL queries
├── static/
│   └── style.css           # Responsive CSS3 stylesheet
├── templates/
│   ├── login.html
│   ├── admin_dashboard.html
│   ├── student_form.html
│   ├── attendance_entry.html
│   ├── admin_reports.html
│   └── student_portal.html
└── tests/
    └── test_portal.py      # Unit & HTTP integration tests
```

## How to Run

1. Open a terminal inside `Student_Attendance_Portal_Management_System`:
   ```bash
   python app.py
   ```
2. Open your browser at:
   `http://127.0.0.1:5000`

### Demo Credentials
- **Student Login:** `BCA202601` / `student123`
- **Admin Login:** `admin` / `admin123`

## Run Tests
```bash
python -m unittest discover -s tests -v
```

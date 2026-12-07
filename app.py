"""
app.py - Multi-Campus University Complaint & Maintenance System
Enhanced with:
  - Role & branch-scoped dashboard summary KPIs and chart datasets
  - In-app notifications system (DB-backed + JSON polling + mark-as-read)
  - Student complaint detail & follow-up comments thread
  - Server-side pagination across complaints, audit logs, costs, parts, transfers
  - Extended Reports datasets + formula-safe CSV export
All original security controls (CSRF, pbkdf2:sha256, login lockout, parameterized
SQL, branch_id from session only, and tamper-proof audit logging) are preserved.
Run with:  python app.py
"""
import csv
import io
import math
from datetime import datetime, timedelta
from functools import wraps

import mysql.connector
from flask import (
    Flask,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

import audit
import backup
import escalation
from config import SECRET_KEY
from db import get_connection

app = Flask(__name__)
app.secret_key = SECRET_KEY

# ---- Security: CSRF protection + secure session cookies ----
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["PERMANENT_SESSION_LIFETIME"] = 1800  # 30 minutes

csrf = CSRFProtect(app)


# ---------------------------------------------------------------
# Auth & Role Decorators
# ---------------------------------------------------------------
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def role_required(*allowed_roles):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))
            if session.get("role") not in allowed_roles:
                flash("You do not have permission to view that page.", "error")
                return redirect(url_for("dashboard"))
            return f(*args, **kwargs)
        return wrapper
    return decorator


# ---------------------------------------------------------------
# Internal Helpers (Pagination, Summary KPIs, Notifications, CSV)
# ---------------------------------------------------------------
def parse_page_arg(param_name="page", default=1):
    """Safely parse a positive integer page number from query string."""
    raw = request.args.get(param_name, default)
    try:
        val = int(raw)
        return val if val >= 1 else 1
    except (TypeError, ValueError):
        return 1


def build_pagination(total_items, page, per_page):
    """Compute pagination metadata dictionary for Jinja templates."""
    total_pages = max(1, math.ceil(total_items / per_page)) if total_items else 1
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * per_page
    return {
        "page": safe_page,
        "per_page": per_page,
        "total_items": total_items,
        "total_pages": total_pages,
        "offset": offset,
        "has_prev": safe_page > 1,
        "has_next": safe_page < total_pages,
    }


def sanitize_csv_cell(value):
    """
    Neutralize spreadsheet formula injection (=, +, -, @, tab, CR)
    before streaming any database text into a CSV download.
    """
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def create_notification(conn, user_id, branch_id, complaint_id, notif_type, title, message):
    """
    Insert a notification row for a user. Fails gracefully if the optional
    migration_enhancements.sql table has not been applied yet.
    """
    if not user_id:
        return
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO notifications (user_id, branch_id, complaint_id, notif_type, title, message) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (user_id, branch_id, complaint_id, notif_type, title[:120], message[:300]),
        )
        cur.close()
    except mysql.connector.Error:
        # Keeps core workflows operational even before migration SQL is executed.
        pass


def get_dashboard_summary(cur, role, user_id, branch_id):
    """
    Compute the 4 scoped summary KPIs and Chart.js breakdown dataset
    exclusively from session role, user_id, and branch_id.
    """
    where_clauses = []
    params = []

    if role == "super_admin":
        pass  # Super Admin views across all campuses
    elif role == "branch_admin":
        where_clauses.append("branch_id = %s")
        params.append(branch_id)
    elif role == "staff":
        where_clauses.append("branch_id = %s AND assigned_staff_id = %s")
        params.extend([branch_id, user_id])
    elif role == "student":
        where_clauses.append("branch_id = %s AND student_id = %s")
        params.extend([branch_id, user_id])

    where_sql = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    # 1. KPI metrics in a single parameterized aggregation query
    cur.execute(
        f"SELECT "
        f"  COUNT(*) AS total_complaints, "
        f"  COALESCE(SUM(CASE WHEN status = 'Resolved' AND resolved_at >= DATE_SUB(NOW(), INTERVAL 7 DAY) THEN 1 ELSE 0 END), 0) AS resolved_this_week, "
        f"  AVG(CASE WHEN status = 'Resolved' AND resolved_at IS NOT NULL THEN TIMESTAMPDIFF(HOUR, created_at, resolved_at) END) AS avg_hours, "
        f"  COALESCE(SUM(CASE WHEN status IN ('Open', 'In Progress') AND priority IN ('High', 'Critical') THEN 1 ELSE 0 END), 0) AS open_high_priority, "
        f"  COALESCE(SUM(CASE WHEN status = 'Open' THEN 1 ELSE 0 END), 0) AS status_open, "
        f"  COALESCE(SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END), 0) AS status_in_progress, "
        f"  COALESCE(SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END), 0) AS status_resolved "
        f"FROM complaints{where_sql}",
        tuple(params),
    )
    row = cur.fetchone() or {}

    avg_hours = round(float(row["avg_hours"]), 1) if row.get("avg_hours") is not None else None

    summary = {
        "total_complaints": int(row.get("total_complaints") or 0),
        "resolved_this_week": int(row.get("resolved_this_week") or 0),
        "avg_resolution_hours": avg_hours,
        "open_high_priority": int(row.get("open_high_priority") or 0),
        "status_counts": {
            "Open": int(row.get("status_open") or 0),
            "In Progress": int(row.get("status_in_progress") or 0),
            "Resolved": int(row.get("status_resolved") or 0),
        },
    }

    # 2. Secondary chart series scoped by role:
    #    - super_admin: complaints by campus
    #    - branch_admin/staff/student: complaints by priority
    if role == "super_admin":
        cur.execute(
            "SELECT b.branch_name AS label, COUNT(c.complaint_id) AS total "
            "FROM branches b LEFT JOIN complaints c ON c.branch_id = b.branch_id "
            "GROUP BY b.branch_id, b.branch_name ORDER BY b.branch_name"
        )
        chart_rows = cur.fetchall()
        summary["chart_title"] = "Complaints by Campus"
    else:
        cur.execute(
            f"SELECT priority AS label, COUNT(*) AS total "
            f"FROM complaints{where_sql} "
            f"GROUP BY priority ORDER BY FIELD(priority, 'Low', 'Medium', 'High', 'Critical')",
            tuple(params),
        )
        priority_map = {r["label"]: int(r["total"]) for r in cur.fetchall()}
        chart_rows = [
            {"label": p, "total": priority_map.get(p, 0)}
            for p in ("Low", "Medium", "High", "Critical")
        ]
        summary["chart_title"] = "Complaints by Priority"

    summary["chart_labels"] = [r["label"] for r in chart_rows]
    summary["chart_values"] = [int(r["total"]) for r in chart_rows]
    return summary


# ---------------------------------------------------------------
# Core Auth Routes
# ---------------------------------------------------------------
@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return render_template("landing.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_connection()
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT * FROM users WHERE username = %s AND is_active = 1",
            (username,),
        )
        user = cur.fetchone()

        if user and user["locked_until"] and user["locked_until"] > datetime.now():
            minutes_left = int((user["locked_until"] - datetime.now()).total_seconds() / 60) + 1
            cur.close()
            conn.close()
            audit.log_action(
                "LOGIN",
                f"Blocked login attempt for locked account '{username}'",
                "FAILED",
                user_id=None,
                username=username,
                branch_id=None,
            )
            flash(
                f"Account locked due to too many failed attempts. Try again in {minutes_left} minute(s).",
                "error",
            )
            return render_template("login.html")

        if user and check_password_hash(user["password_hash"], password):
            cur2 = conn.cursor()
            cur2.execute(
                "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE user_id = %s",
                (user["user_id"],),
            )
            conn.commit()
            cur2.close()
            cur.close()
            conn.close()

            session.clear()
            session["user_id"] = user["user_id"]
            session["username"] = user["username"]
            session["full_name"] = user["full_name"]
            session["role"] = user["role"]
            session["branch_id"] = user["branch_id"]
            session["dept_id"] = user["dept_id"]
            audit.log_action(
                "LOGIN",
                f"Successful login as {user['role']}",
                "SUCCESS",
                user_id=user["user_id"],
                username=user["username"],
                branch_id=user["branch_id"],
            )
            return redirect(url_for("dashboard"))

        if user:
            new_attempts = user["failed_attempts"] + 1
            cur2 = conn.cursor()
            if new_attempts >= 5:
                locked_until = datetime.now() + timedelta(minutes=15)
                cur2.execute(
                    "UPDATE users SET failed_attempts = %s, locked_until = %s WHERE user_id = %s",
                    (new_attempts, locked_until, user["user_id"]),
                )
                audit.log_action(
                    "LOGIN",
                    f"Account '{username}' locked for 15 minutes after 5 failed attempts",
                    "FAILED",
                    user_id=user["user_id"],
                    username=username,
                    branch_id=user["branch_id"],
                )
                flash("Too many failed attempts. Account locked for 15 minutes.", "error")
            else:
                cur2.execute(
                    "UPDATE users SET failed_attempts = %s WHERE user_id = %s",
                    (new_attempts, user["user_id"]),
                )
                audit.log_action(
                    "LOGIN",
                    f"Failed login attempt {new_attempts}/5 for username '{username}'",
                    "FAILED",
                    user_id=user["user_id"],
                    username=username,
                    branch_id=user["branch_id"],
                )
                flash("Invalid username or password.", "error")
            conn.commit()
            cur2.close()
        else:
            audit.log_action(
                "LOGIN",
                f"Failed login attempt for unknown username '{username}'",
                "FAILED",
                user_id=None,
                username=username,
                branch_id=None,
            )
            flash("Invalid username or password.", "error")

        cur.close()
        conn.close()
        return render_template("login.html")

    return render_template("login.html")


@app.route("/logout")
def logout():
    if "user_id" in session:
        audit.log_action("LOGOUT", "User logged out", "SUCCESS")
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    role = session.get("role")
    if role == "super_admin":
        return redirect(url_for("super_admin_dashboard"))
    if role == "branch_admin":
        return redirect(url_for("branch_admin_dashboard"))
    if role == "staff":
        return redirect(url_for("staff_dashboard"))
    if role == "student":
        return redirect(url_for("student_dashboard"))
    flash("Unknown role on this account.", "error")
    return redirect(url_for("logout"))


# ---------------------------------------------------------------
# Super Admin Dashboard & Management
# ---------------------------------------------------------------
@app.route("/super-admin")
@role_required("super_admin")
def super_admin_dashboard():
    page = parse_page_arg("page", 1)
    per_page = 10
    status_filter = request.args.get("status", "").strip()
    if status_filter not in ("Open", "In Progress", "Resolved"):
        status_filter = ""

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    summary = get_dashboard_summary(cur, "super_admin", session["user_id"], None)

    cur.execute(
        "SELECT b.branch_id, b.branch_name, b.city, b.address, b.is_active, "
        "  COUNT(c.complaint_id) AS complaint_count "
        "FROM branches b LEFT JOIN complaints c ON c.branch_id = b.branch_id "
        "GROUP BY b.branch_id, b.branch_name, b.city, b.address, b.is_active "
        "ORDER BY b.branch_id"
    )
    branches = cur.fetchall()

    # Paginated campus-wide complaints overview for Super Admin
    count_sql = "SELECT COUNT(*) AS cnt FROM complaints"
    count_params = []
    if status_filter:
        count_sql += " WHERE status = %s"
        count_params.append(status_filter)
    cur.execute(count_sql, tuple(count_params))
    total_complaints = cur.fetchone()["cnt"]
    pagination = build_pagination(total_complaints, page, per_page)

    list_sql = (
        "SELECT c.complaint_id, c.title, c.status, c.priority, c.created_at, "
        "  b.branch_name, cat.category_name, st.full_name AS student_name "
        "FROM complaints c "
        "JOIN branches b ON c.branch_id = b.branch_id "
        "JOIN categories cat ON c.category_id = cat.category_id "
        "JOIN users st ON c.student_id = st.user_id"
    )
    list_params = []
    if status_filter:
        list_sql += " WHERE c.status = %s"
        list_params.append(status_filter)
    list_sql += " ORDER BY c.created_at DESC LIMIT %s OFFSET %s"
    list_params.extend([pagination["per_page"], pagination["offset"]])
    cur.execute(list_sql, tuple(list_params))
    recent_complaints = cur.fetchall()

    cur.close()
    conn.close()
    return render_template(
        "dashboard_super_admin.html",
        branches=branches,
        summary=summary,
        complaints=recent_complaints,
        pagination=pagination,
        status_filter=status_filter,
    )


@app.route("/super-admin/add-branch", methods=["GET", "POST"])
@role_required("super_admin")
def add_branch():
    if request.method == "POST":
        branch_name = request.form.get("branch_name", "").strip()
        city = request.form.get("city", "").strip()
        address = request.form.get("address", "").strip()

        if not branch_name or not city:
            flash("Branch name and city are required.", "error")
            return render_template("add_branch.html")

        conn = get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                "INSERT INTO branches (branch_name, city, address) VALUES (%s,%s,%s)",
                (branch_name, city, address),
            )
            conn.commit()
            audit.log_action("ADD_BRANCH", f"Added branch '{branch_name}' ({city})")
            flash(f"Branch '{branch_name}' added.", "success")
        except mysql.connector.IntegrityError:
            audit.log_action("ADD_BRANCH", f"Failed: branch name '{branch_name}' already exists", "FAILED")
            flash("A branch with that name already exists.", "error")
        finally:
            cur.close()
            conn.close()
        return redirect(url_for("super_admin_dashboard"))

    return render_template("add_branch.html")


@app.route("/super-admin/add-admin", methods=["GET", "POST"])
@role_required("super_admin")
def add_branch_admin():
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT branch_id, branch_name FROM branches WHERE is_active = 1 ORDER BY branch_name")
    branches = cur.fetchall()

    if request.method == "POST":
        branch_id = request.form.get("branch_id")
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()

        valid_ids = [str(b["branch_id"]) for b in branches]
        if branch_id not in valid_ids or not username or not password or not full_name:
            flash("Please fill all fields and choose a valid branch.", "error")
            cur.close()
            conn.close()
            return render_template("add_admin.html", branches=branches)

        cur2 = conn.cursor()
        try:
            cur2.execute(
                "INSERT INTO users (branch_id, username, password_hash, full_name, email, role) "
                "VALUES (%s,%s,%s,%s,%s,'branch_admin')",
                (
                    branch_id,
                    username,
                    generate_password_hash(password, method="pbkdf2:sha256"),
                    full_name,
                    email,
                ),
            )
            conn.commit()
            audit.log_action(
                "ADD_USER", f"Created branch_admin '{username}' for branch_id {branch_id}"
            )
            flash(f"Branch Admin '{username}' created.", "success")
        except mysql.connector.IntegrityError:
            audit.log_action("ADD_USER", f"Failed: username '{username}' already exists", "FAILED")
            flash("That username already exists.", "error")
        finally:
            cur2.close()
            cur.close()
            conn.close()
        return redirect(url_for("super_admin_dashboard"))

    cur.close()
    conn.close()
    return render_template("add_admin.html", branches=branches)


# ---------------------------------------------------------------
# Branch Admin Dashboard & User Management
# ---------------------------------------------------------------
@app.route("/branch-admin")
@role_required("branch_admin")
def branch_admin_dashboard():
    branch_id = session["branch_id"]
    page = parse_page_arg("page", 1)
    per_page = 10
    status_filter = request.args.get("status", "").strip()
    if status_filter not in ("Open", "In Progress", "Resolved"):
        status_filter = ""

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT branch_name, city FROM branches WHERE branch_id = %s", (branch_id,))
    branch = cur.fetchone()

    summary = get_dashboard_summary(cur, "branch_admin", session["user_id"], branch_id)

    count_sql = "SELECT COUNT(*) AS cnt FROM complaints WHERE branch_id = %s"
    count_params = [branch_id]
    if status_filter:
        count_sql += " AND status = %s"
        count_params.append(status_filter)
    cur.execute(count_sql, tuple(count_params))
    pagination = build_pagination(cur.fetchone()["cnt"], page, per_page)

    list_sql = (
        "SELECT c.complaint_id, c.title, c.status, c.priority, c.created_at, "
        "  cat.category_name, stu.full_name AS student_name, stf.full_name AS staff_name "
        "FROM complaints c "
        "JOIN categories cat ON c.category_id = cat.category_id "
        "JOIN users stu ON c.student_id = stu.user_id "
        "LEFT JOIN users stf ON c.assigned_staff_id = stf.user_id "
        "WHERE c.branch_id = %s"
    )
    list_params = [branch_id]
    if status_filter:
        list_sql += " AND c.status = %s"
        list_params.append(status_filter)
    list_sql += " ORDER BY c.created_at DESC LIMIT %s OFFSET %s"
    list_params.extend([pagination["per_page"], pagination["offset"]])
    cur.execute(list_sql, tuple(list_params))
    complaints = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "dashboard_branch_admin.html",
        branch=branch,
        complaints=complaints,
        summary=summary,
        pagination=pagination,
        status_filter=status_filter,
    )


@app.route("/branch-admin/add-user", methods=["GET", "POST"])
@role_required("branch_admin")
def add_user():
    branch_id = session["branch_id"]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT dept_id, dept_name FROM departments ORDER BY dept_name")
    departments = cur.fetchall()

    if request.method == "POST":
        role = request.form.get("role")
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        dept_id = request.form.get("dept_id") or None
        reg_no = request.form.get("reg_no", "").strip() or None

        if role not in ("staff", "student") or not username or not password or not full_name:
            flash("Please fill all required fields correctly.", "error")
            cur.close()
            conn.close()
            return render_template("add_user.html", departments=departments)

        if role == "staff" and not dept_id:
            flash("Please choose a department for staff.", "error")
            cur.close()
            conn.close()
            return render_template("add_user.html", departments=departments)

        cur2 = conn.cursor()
        try:
            cur2.execute(
                "INSERT INTO users (branch_id, username, password_hash, full_name, email, "
                "role, dept_id, reg_no) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    branch_id,
                    username,
                    generate_password_hash(password, method="pbkdf2:sha256"),
                    full_name,
                    email,
                    role,
                    dept_id if role == "staff" else None,
                    reg_no if role == "student" else None,
                ),
            )
            conn.commit()
            audit.log_action(
                "ADD_USER", f"Added {role} '{username}' to branch_id {branch_id}"
            )
            flash(f"{role.capitalize()} '{username}' added to your branch.", "success")
        except mysql.connector.IntegrityError:
            audit.log_action("ADD_USER", f"Failed: username '{username}' already exists", "FAILED")
            flash("That username already exists.", "error")
        finally:
            cur2.close()
            cur.close()
            conn.close()
        return redirect(url_for("branch_admin_dashboard"))

    cur.close()
    conn.close()
    return render_template("add_user.html", departments=departments)


@app.route("/escalate-overdue", methods=["POST"])
@role_required("branch_admin", "super_admin")
def escalate_overdue_route():
    if session["role"] == "branch_admin":
        count = escalation.escalate_overdue(branch_id=session["branch_id"])
        audit.log_action(
            "ESCALATE_OVERDUE",
            f"Manual overdue escalation on branch_id {session['branch_id']}: {count} escalated",
        )
    else:
        count = escalation.escalate_overdue(branch_id=None)
        audit.log_action(
            "ESCALATE_OVERDUE",
            f"Manual overdue escalation across all branches: {count} escalated",
        )
    flash(f"{count} complaint(s) escalated.", "success")
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------
# Staff Dashboard & Complaint Updates
# ---------------------------------------------------------------
@app.route("/staff")
@role_required("staff")
def staff_dashboard():
    branch_id = session["branch_id"]
    user_id = session["user_id"]
    page = parse_page_arg("page", 1)
    per_page = 10
    status_filter = request.args.get("status", "").strip()
    if status_filter not in ("Open", "In Progress", "Resolved"):
        status_filter = ""

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    summary = get_dashboard_summary(cur, "staff", user_id, branch_id)

    count_sql = "SELECT COUNT(*) AS cnt FROM complaints WHERE branch_id = %s AND assigned_staff_id = %s"
    count_params = [branch_id, user_id]
    if status_filter:
        count_sql += " AND status = %s"
        count_params.append(status_filter)
    cur.execute(count_sql, tuple(count_params))
    pagination = build_pagination(cur.fetchone()["cnt"], page, per_page)

    list_sql = (
        "SELECT c.complaint_id, c.title, c.status, c.priority, c.created_at, c.location, "
        "  cat.category_name, stu.full_name AS student_name "
        "FROM complaints c "
        "JOIN categories cat ON c.category_id = cat.category_id "
        "JOIN users stu ON c.student_id = stu.user_id "
        "WHERE c.branch_id = %s AND c.assigned_staff_id = %s"
    )
    list_params = [branch_id, user_id]
    if status_filter:
        list_sql += " AND c.status = %s"
        list_params.append(status_filter)
    list_sql += " ORDER BY c.created_at DESC LIMIT %s OFFSET %s"
    list_params.extend([pagination["per_page"], pagination["offset"]])
    cur.execute(list_sql, tuple(list_params))
    my_complaints = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "dashboard_staff.html",
        complaints=my_complaints,
        summary=summary,
        pagination=pagination,
        status_filter=status_filter,
    )


@app.route("/staff/update/<int:complaint_id>", methods=["GET", "POST"])
@role_required("staff")
def update_complaint(complaint_id):
    branch_id = session["branch_id"]
    staff_id = session["user_id"]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT c.*, cat.category_name, stu.full_name AS student_name "
        "FROM complaints c "
        "JOIN categories cat ON c.category_id = cat.category_id "
        "JOIN users stu ON c.student_id = stu.user_id "
        "WHERE c.complaint_id = %s AND c.branch_id = %s AND c.assigned_staff_id = %s",
        (complaint_id, branch_id, staff_id),
    )
    complaint = cur.fetchone()

    if not complaint:
        cur.close()
        conn.close()
        flash("That complaint does not exist or is not assigned to you.", "error")
        return redirect(url_for("staff_dashboard"))

    if request.method == "POST":
        new_status = request.form.get("status")
        notes = request.form.get("resolution_notes", "").strip()

        if new_status not in ("Open", "In Progress", "Resolved"):
            flash("Invalid status.", "error")
            cur.close()
            conn.close()
            return redirect(url_for("staff_dashboard"))

        cur2 = conn.cursor()
        if new_status == "Resolved":
            cur2.execute(
                "UPDATE complaints SET status=%s, resolution_notes=%s, resolved_at=NOW() "
                "WHERE complaint_id=%s AND branch_id=%s AND assigned_staff_id=%s",
                (new_status, notes, complaint_id, branch_id, staff_id),
            )
        else:
            cur2.execute(
                "UPDATE complaints SET status=%s, resolution_notes=%s "
                "WHERE complaint_id=%s AND branch_id=%s AND assigned_staff_id=%s",
                (new_status, notes, complaint_id, branch_id, staff_id),
            )

        # Notify the student whenever status or resolution notes change
        notif_title = f"Complaint #{complaint_id} updated: {new_status}"
        notif_msg = f"'{complaint['title']}' is now {new_status}."
        if notes:
            notif_msg = f"'{complaint['title']}' is now {new_status} — {notes}"
        create_notification(
            conn,
            user_id=complaint["student_id"],
            branch_id=branch_id,
            complaint_id=complaint_id,
            notif_type="STATUS_CHANGE",
            title=notif_title,
            message=notif_msg,
        )

        conn.commit()
        audit.log_action(
            "UPDATE_COMPLAINT",
            f"Updated complaint #{complaint_id} to '{new_status}'",
        )
        cur2.close()
        cur.close()
        conn.close()
        flash("Complaint updated.", "success")
        return redirect(url_for("staff_dashboard"))

    # Fetch existing follow-up comments so staff sees student context while updating
    comments = []
    try:
        cur.execute(
            "SELECT cc.comment_id, cc.comment_text, cc.created_at, u.full_name, u.role "
            "FROM complaint_comments cc JOIN users u ON cc.user_id = u.user_id "
            "WHERE cc.complaint_id = %s AND cc.branch_id = %s ORDER BY cc.created_at ASC",
            (complaint_id, branch_id),
        )
        comments = cur.fetchall()
    except mysql.connector.Error:
        comments = []

    cur.close()
    conn.close()
    return render_template("update_complaint.html", complaint=complaint, comments=comments)


# ---------------------------------------------------------------
# Student Dashboard & Complaint Submission
# ---------------------------------------------------------------
@app.route("/student")
@role_required("student")
def student_dashboard():
    branch_id = session["branch_id"]
    user_id = session["user_id"]
    page = parse_page_arg("page", 1)
    per_page = 10
    status_filter = request.args.get("status", "").strip()
    if status_filter not in ("Open", "In Progress", "Resolved"):
        status_filter = ""

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT branch_name FROM branches WHERE branch_id = %s", (branch_id,))
    branch = cur.fetchone()

    summary = get_dashboard_summary(cur, "student", user_id, branch_id)

    count_sql = "SELECT COUNT(*) AS cnt FROM complaints WHERE branch_id = %s AND student_id = %s"
    count_params = [branch_id, user_id]
    if status_filter:
        count_sql += " AND status = %s"
        count_params.append(status_filter)
    cur.execute(count_sql, tuple(count_params))
    pagination = build_pagination(cur.fetchone()["cnt"], page, per_page)

    list_sql = (
        "SELECT c.complaint_id, c.title, c.status, c.priority, c.created_at, "
        "  cat.category_name, stf.full_name AS staff_name "
        "FROM complaints c "
        "JOIN categories cat ON c.category_id = cat.category_id "
        "LEFT JOIN users stf ON c.assigned_staff_id = stf.user_id "
        "WHERE c.branch_id = %s AND c.student_id = %s"
    )
    list_params = [branch_id, user_id]
    if status_filter:
        list_sql += " AND c.status = %s"
        list_params.append(status_filter)
    list_sql += " ORDER BY c.created_at DESC LIMIT %s OFFSET %s"
    list_params.extend([pagination["per_page"], pagination["offset"]])
    cur.execute(list_sql, tuple(list_params))
    my_complaints = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "dashboard_student.html",
        branch=branch,
        complaints=my_complaints,
        summary=summary,
        pagination=pagination,
        status_filter=status_filter,
    )


@app.route("/student/submit", methods=["GET", "POST"])
@role_required("student")
def submit_complaint():
    branch_id = session["branch_id"]
    student_id = session["user_id"]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT category_id, category_name, dept_id FROM categories ORDER BY category_name")
    categories = cur.fetchall()

    if request.method == "POST":
        category_id = request.form.get("category_id")
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        location = request.form.get("location", "").strip()

        valid_ids = [str(c["category_id"]) for c in categories]
        if category_id not in valid_ids or not title:
            flash("Please choose a category and enter a title.", "error")
            cur.close()
            conn.close()
            return render_template("submit_complaint.html", categories=categories)

        dept_id = next(c["dept_id"] for c in categories if str(c["category_id"]) == category_id)

        cur.execute(
            "SELECT u.user_id, COUNT(c.complaint_id) AS load_count "
            "FROM users u "
            "LEFT JOIN complaints c ON c.assigned_staff_id = u.user_id "
            "AND c.status IN ('Open','In Progress') "
            "WHERE u.role = 'staff' AND u.branch_id = %s AND u.dept_id = %s AND u.is_active = 1 "
            "GROUP BY u.user_id ORDER BY load_count ASC LIMIT 1",
            (branch_id, dept_id),
        )
        staff_row = cur.fetchone()
        assigned_staff_id = staff_row["user_id"] if staff_row else None

        cur2 = conn.cursor()
        cur2.execute(
            "INSERT INTO complaints (branch_id, student_id, category_id, title, description, "
            "location, assigned_staff_id) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (branch_id, student_id, category_id, title, description, location, assigned_staff_id),
        )
        new_complaint_id = cur2.lastrowid

        # Notify assigned staff member of their new ticket
        if assigned_staff_id:
            create_notification(
                conn,
                user_id=assigned_staff_id,
                branch_id=branch_id,
                complaint_id=new_complaint_id,
                notif_type="NEW_ASSIGNMENT",
                title=f"New assignment: #{new_complaint_id}",
                message=f"You have been assigned '{title}'" + (f" ({location})" if location else "."),
            )

        conn.commit()
        audit.log_action(
            "SUBMIT_COMPLAINT",
            f"Submitted complaint #{new_complaint_id}: {title}",
        )
        cur2.close()
        cur.close()
        conn.close()

        if assigned_staff_id:
            flash("Complaint submitted and assigned to a staff member.", "success")
        else:
            flash("Complaint submitted, but no staff is currently available in that department.", "error")
        return redirect(url_for("student_dashboard"))

    cur.close()
    conn.close()
    return render_template("submit_complaint.html", categories=categories)


# ---------------------------------------------------------------
# Complaint Detail & Student Follow-Up Notes
# ---------------------------------------------------------------
def _fetch_scoped_complaint(cur, complaint_id):
    """
    Retrieve a complaint only if the current session role, user_id, and
    branch_id are authorized to access it. Never reads branch_id from URL/form.
    """
    role = session.get("role")
    user_id = session.get("user_id")
    branch_id = session.get("branch_id")

    base_sql = (
        "SELECT c.*, b.branch_name, cat.category_name, d.dept_name, "
        "  stu.full_name AS student_name, stu.reg_no AS student_reg_no, "
        "  stf.full_name AS staff_name "
        "FROM complaints c "
        "JOIN branches b ON c.branch_id = b.branch_id "
        "JOIN categories cat ON c.category_id = cat.category_id "
        "JOIN departments d ON cat.dept_id = d.dept_id "
        "JOIN users stu ON c.student_id = stu.user_id "
        "LEFT JOIN users stf ON c.assigned_staff_id = stf.user_id "
        "WHERE c.complaint_id = %s"
    )
    params = [complaint_id]

    if role == "super_admin":
        pass
    elif role == "branch_admin":
        base_sql += " AND c.branch_id = %s"
        params.append(branch_id)
    elif role == "staff":
        base_sql += " AND c.branch_id = %s AND c.assigned_staff_id = %s"
        params.extend([branch_id, user_id])
    elif role == "student":
        base_sql += " AND c.branch_id = %s AND c.student_id = %s"
        params.extend([branch_id, user_id])
    else:
        return None

    cur.execute(base_sql, tuple(params))
    return cur.fetchone()


@app.route("/complaints/<int:complaint_id>")
@login_required
def complaint_detail(complaint_id):
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    complaint = _fetch_scoped_complaint(cur, complaint_id)

    if not complaint:
        cur.close()
        conn.close()
        flash("Complaint not found or you do not have access to view it.", "error")
        return redirect(url_for("dashboard"))

    comments = []
    try:
        cur.execute(
            "SELECT cc.comment_id, cc.comment_text, cc.created_at, "
            "  u.full_name AS author_name, u.role AS author_role "
            "FROM complaint_comments cc "
            "JOIN users u ON cc.user_id = u.user_id "
            "WHERE cc.complaint_id = %s AND cc.branch_id = %s "
            "ORDER BY cc.created_at ASC",
            (complaint_id, complaint["branch_id"]),
        )
        comments = cur.fetchall()
    except mysql.connector.Error:
        comments = []

    linked_costs = []
    if session.get("role") in ("branch_admin", "super_admin"):
        cur.execute(
            "SELECT rc.cost_id, rc.description, rc.amount, rc.recorded_at, u.full_name AS recorded_by_name "
            "FROM repair_costs rc JOIN users u ON rc.recorded_by = u.user_id "
            "WHERE rc.complaint_id = %s AND rc.branch_id = %s ORDER BY rc.recorded_at DESC",
            (complaint_id, complaint["branch_id"]),
        )
        linked_costs = cur.fetchall()

    cur.close()
    conn.close()

    can_comment = session.get("role") in ("student", "staff", "branch_admin")
    return render_template(
        "complaint_detail.html",
        complaint=complaint,
        comments=comments,
        linked_costs=linked_costs,
        can_comment=can_comment,
    )


@app.route("/complaints/<int:complaint_id>/comment", methods=["POST"])
@login_required
def add_complaint_comment(complaint_id):
    if session.get("role") not in ("student", "staff", "branch_admin"):
        flash("You cannot add follow-up notes on this account.", "error")
        return redirect(url_for("complaint_detail", complaint_id=complaint_id))

    comment_text = request.form.get("comment_text", "").strip()
    if not comment_text:
        flash("Please write a follow-up note before posting.", "error")
        return redirect(url_for("complaint_detail", complaint_id=complaint_id))
    if len(comment_text) > 1000:
        flash("Follow-up note must be 1000 characters or fewer.", "error")
        return redirect(url_for("complaint_detail", complaint_id=complaint_id))

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    complaint = _fetch_scoped_complaint(cur, complaint_id)

    if not complaint:
        cur.close()
        conn.close()
        flash("Complaint not found or unauthorized.", "error")
        return redirect(url_for("dashboard"))

    try:
        cur2 = conn.cursor()
        cur2.execute(
            "INSERT INTO complaint_comments (complaint_id, branch_id, user_id, comment_text) "
            "VALUES (%s, %s, %s, %s)",
            (complaint_id, complaint["branch_id"], session["user_id"], comment_text),
        )

        # Notify the counterparty about the new note
        if session["role"] == "student" and complaint["assigned_staff_id"]:
            create_notification(
                conn,
                user_id=complaint["assigned_staff_id"],
                branch_id=complaint["branch_id"],
                complaint_id=complaint_id,
                notif_type="NEW_COMMENT",
                title=f"Student note on #{complaint_id}",
                message=f"{session['full_name']} commented: {comment_text}",
            )
        elif session["role"] in ("staff", "branch_admin"):
            create_notification(
                conn,
                user_id=complaint["student_id"],
                branch_id=complaint["branch_id"],
                complaint_id=complaint_id,
                notif_type="NEW_COMMENT",
                title=f"New reply on #{complaint_id}",
                message=f"{session['full_name']} replied: {comment_text}",
            )

        conn.commit()
        cur2.close()
        audit.log_action(
            "ADD_COMMENT",
            f"Added follow-up note on complaint #{complaint_id}",
        )
        flash("Follow-up note added.", "success")
    except mysql.connector.Error as e:
        conn.rollback()
        audit.log_action("ADD_COMMENT", f"Failed comment on #{complaint_id}: {e}", "FAILED")
        flash("Could not save note. Ensure the enhancement SQL migration has been run.", "error")
    finally:
        cur.close()
        conn.close()

    return redirect(url_for("complaint_detail", complaint_id=complaint_id))


# ---------------------------------------------------------------
# Notifications API (Top-bar Bell Polling & Mark-As-Read)
# ---------------------------------------------------------------
@app.route("/api/notifications", methods=["GET"])
def api_get_notifications():
    if "user_id" not in session:
        return jsonify({"error": "Authentication required"}), 401

    user_id = session["user_id"]
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            "SELECT COUNT(*) AS unread_count FROM notifications "
            "WHERE user_id = %s AND is_read = 0",
            (user_id,),
        )
        unread_count = int(cur.fetchone()["unread_count"])

        cur.execute(
            "SELECT notification_id, complaint_id, notif_type, title, message, is_read, created_at "
            "FROM notifications WHERE user_id = %s "
            "ORDER BY is_read ASC, created_at DESC LIMIT 15",
            (user_id,),
        )
        rows = cur.fetchall()
        items = []
        for r in rows:
            items.append(
                {
                    "notification_id": r["notification_id"],
                    "complaint_id": r["complaint_id"],
                    "notif_type": r["notif_type"],
                    "title": r["title"],
                    "message": r["message"],
                    "is_read": bool(r["is_read"]),
                    "created_at": r["created_at"].strftime("%b %d, %H:%M") if r["created_at"] else "",
                    "url": url_for("complaint_detail", complaint_id=r["complaint_id"])
                    if r["complaint_id"]
                    else url_for("dashboard"),
                }
            )
    except mysql.connector.Error:
        unread_count = 0
        items = []
    finally:
        cur.close()
        conn.close()

    return jsonify({"unread_count": unread_count, "notifications": items})


@app.route("/api/notifications/<int:notification_id>/read", methods=["POST"])
def api_mark_notification_read(notification_id):
    if "user_id" not in session:
        return jsonify({"error": "Authentication required"}), 401

    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "UPDATE notifications SET is_read = 1 WHERE notification_id = %s AND user_id = %s",
            (notification_id, session["user_id"]),
        )
        conn.commit()
    except mysql.connector.Error:
        pass
    finally:
        cur.close()
        conn.close()
    return jsonify({"ok": True})


@app.route("/api/notifications/read-all", methods=["POST"])
def api_mark_all_notifications_read():
    if "user_id" not in session:
        return jsonify({"error": "Authentication required"}), 401

    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "UPDATE notifications SET is_read = 1 WHERE user_id = %s AND is_read = 0",
            (session["user_id"],),
        )
        conn.commit()
    except mysql.connector.Error:
        pass
    finally:
        cur.close()
        conn.close()
    return jsonify({"ok": True})


# ---------------------------------------------------------------
# Repair Costs (Finance)
# ---------------------------------------------------------------
@app.route("/repair-costs")
@role_required("branch_admin", "super_admin")
def repair_costs():
    page = parse_page_arg("page", 1)
    per_page = 15

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    if session["role"] == "branch_admin":
        branch_id = session["branch_id"]
        cur.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(amount), 0) AS total_amount "
            "FROM repair_costs WHERE branch_id = %s",
            (branch_id,),
        )
        agg = cur.fetchone()
        pagination = build_pagination(agg["cnt"], page, per_page)
        total_amount = float(agg["total_amount"] or 0)

        cur.execute(
            "SELECT rc.cost_id, rc.complaint_id, rc.description, rc.amount, rc.recorded_at, "
            "c.title AS complaint_title, u.full_name AS recorded_by_name "
            "FROM repair_costs rc "
            "JOIN complaints c ON rc.complaint_id = c.complaint_id "
            "JOIN users u ON rc.recorded_by = u.user_id "
            "WHERE rc.branch_id = %s ORDER BY rc.recorded_at DESC LIMIT %s OFFSET %s",
            (branch_id, pagination["per_page"], pagination["offset"]),
        )
    else:
        cur.execute("SELECT COUNT(*) AS cnt, COALESCE(SUM(amount), 0) AS total_amount FROM repair_costs")
        agg = cur.fetchone()
        pagination = build_pagination(agg["cnt"], page, per_page)
        total_amount = float(agg["total_amount"] or 0)

        cur.execute(
            "SELECT rc.cost_id, rc.complaint_id, rc.description, rc.amount, rc.recorded_at, "
            "c.title AS complaint_title, u.full_name AS recorded_by_name, "
            "b.branch_name "
            "FROM repair_costs rc "
            "JOIN complaints c ON rc.complaint_id = c.complaint_id "
            "JOIN users u ON rc.recorded_by = u.user_id "
            "JOIN branches b ON rc.branch_id = b.branch_id "
            "ORDER BY rc.recorded_at DESC LIMIT %s OFFSET %s",
            (pagination["per_page"], pagination["offset"]),
        )
    costs = cur.fetchall()
    cur.close()
    conn.close()
    return render_template(
        "repair_costs.html",
        costs=costs,
        pagination=pagination,
        total_amount=total_amount,
    )


@app.route("/repair-costs/add", methods=["GET", "POST"])
@role_required("branch_admin")
def add_repair_cost():
    branch_id = session["branch_id"]
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT complaint_id, title FROM complaints WHERE branch_id = %s "
        "ORDER BY created_at DESC",
        (branch_id,),
    )
    complaints = cur.fetchall()

    if request.method == "POST":
        complaint_id = request.form.get("complaint_id")
        description = request.form.get("description", "").strip()
        amount = request.form.get("amount", "").strip()

        valid_ids = [str(c["complaint_id"]) for c in complaints]
        try:
            amount_val = float(amount)
        except ValueError:
            amount_val = None

        if complaint_id not in valid_ids or not description or amount_val is None or amount_val <= 0:
            flash("Please choose a valid complaint and enter a positive amount.", "error")
            cur.close()
            conn.close()
            return render_template("add_repair_cost.html", complaints=complaints)

        cur2 = conn.cursor()
        cur2.execute(
            "INSERT INTO repair_costs (branch_id, complaint_id, description, amount, recorded_by) "
            "VALUES (%s,%s,%s,%s,%s)",
            (branch_id, complaint_id, description, amount_val, session["user_id"]),
        )
        conn.commit()
        audit.log_action(
            "ADD_REPAIR_COST",
            f"Rs.{amount_val} recorded for complaint #{complaint_id}: {description}",
        )
        cur2.close()
        cur.close()
        conn.close()
        flash("Repair cost recorded.", "success")
        return redirect(url_for("repair_costs"))

    cur.close()
    conn.close()
    return render_template("add_repair_cost.html", complaints=complaints)


# ---------------------------------------------------------------
# Spare Parts & Cross-Campus Stock Transfers
# ---------------------------------------------------------------
@app.route("/spare-parts")
@role_required("branch_admin", "super_admin")
def spare_parts():
    page = parse_page_arg("page", 1)
    per_page = 15

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    if session["role"] == "branch_admin":
        branch_id = session["branch_id"]
        cur.execute("SELECT COUNT(*) AS cnt FROM spare_parts WHERE branch_id = %s", (branch_id,))
        pagination = build_pagination(cur.fetchone()["cnt"], page, per_page)
        cur.execute(
            "SELECT part_id, part_name, quantity, unit_cost FROM spare_parts "
            "WHERE branch_id = %s ORDER BY part_name LIMIT %s OFFSET %s",
            (branch_id, pagination["per_page"], pagination["offset"]),
        )
    else:
        cur.execute("SELECT COUNT(*) AS cnt FROM spare_parts")
        pagination = build_pagination(cur.fetchone()["cnt"], page, per_page)
        cur.execute(
            "SELECT sp.part_id, sp.part_name, sp.quantity, sp.unit_cost, b.branch_name "
            "FROM spare_parts sp JOIN branches b ON sp.branch_id = b.branch_id "
            "ORDER BY b.branch_name, sp.part_name LIMIT %s OFFSET %s",
            (pagination["per_page"], pagination["offset"]),
        )
    parts = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("spare_parts.html", parts=parts, pagination=pagination)


@app.route("/stock-transfers")
@role_required("branch_admin", "super_admin")
def stock_transfers():
    page = parse_page_arg("page", 1)
    per_page = 15

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    if session["role"] == "branch_admin":
        branch_id = session["branch_id"]
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM stock_transfers "
            "WHERE from_branch_id = %s OR to_branch_id = %s",
            (branch_id, branch_id),
        )
        pagination = build_pagination(cur.fetchone()["cnt"], page, per_page)

        cur.execute(
            "SELECT st.transfer_id, st.part_name, st.quantity, st.status, st.requested_at, "
            "fb.branch_name AS from_branch, tb.branch_name AS to_branch, "
            "req.full_name AS requested_by_name "
            "FROM stock_transfers st "
            "JOIN branches fb ON st.from_branch_id = fb.branch_id "
            "JOIN branches tb ON st.to_branch_id = tb.branch_id "
            "JOIN users req ON st.requested_by = req.user_id "
            "WHERE st.from_branch_id = %s OR st.to_branch_id = %s "
            "ORDER BY st.requested_at DESC LIMIT %s OFFSET %s",
            (branch_id, branch_id, pagination["per_page"], pagination["offset"]),
        )
        transfers = cur.fetchall()

        cur.execute(
            "SELECT st.transfer_id, st.part_name, st.quantity, st.status, st.requested_at, "
            "tb.branch_name AS to_branch, req.full_name AS requested_by_name "
            "FROM stock_transfers st "
            "JOIN branches tb ON st.to_branch_id = tb.branch_id "
            "JOIN users req ON st.requested_by = req.user_id "
            "WHERE st.from_branch_id = %s AND st.status = 'Requested' "
            "ORDER BY st.requested_at",
            (branch_id,),
        )
        pending_to_approve = cur.fetchall()
    else:
        cur.execute("SELECT COUNT(*) AS cnt FROM stock_transfers")
        pagination = build_pagination(cur.fetchone()["cnt"], page, per_page)

        cur.execute(
            "SELECT st.transfer_id, st.part_name, st.quantity, st.status, st.requested_at, "
            "fb.branch_name AS from_branch, tb.branch_name AS to_branch, "
            "req.full_name AS requested_by_name "
            "FROM stock_transfers st "
            "JOIN branches fb ON st.from_branch_id = fb.branch_id "
            "JOIN branches tb ON st.to_branch_id = tb.branch_id "
            "JOIN users req ON st.requested_by = req.user_id "
            "ORDER BY st.requested_at DESC LIMIT %s OFFSET %s",
            (pagination["per_page"], pagination["offset"]),
        )
        transfers = cur.fetchall()
        pending_to_approve = []

    cur.close()
    conn.close()
    return render_template(
        "stock_transfers.html",
        transfers=transfers,
        pending_to_approve=pending_to_approve,
        pagination=pagination,
    )


@app.route("/stock-transfers/request", methods=["GET", "POST"])
@role_required("branch_admin")
def request_stock_transfer():
    my_branch_id = session["branch_id"]
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT branch_id, branch_name FROM branches "
        "WHERE branch_id != %s AND is_active = 1 ORDER BY branch_name",
        (my_branch_id,),
    )
    other_branches = cur.fetchall()

    cur.execute(
        "SELECT DISTINCT part_name FROM spare_parts WHERE branch_id = %s ORDER BY part_name",
        (my_branch_id,),
    )
    part_names = [row["part_name"] for row in cur.fetchall()]

    if request.method == "POST":
        from_branch_id = request.form.get("from_branch_id")
        part_name = request.form.get("part_name", "").strip()
        quantity = request.form.get("quantity", "").strip()

        valid_branch_ids = [str(b["branch_id"]) for b in other_branches]
        try:
            qty_val = int(quantity)
        except ValueError:
            qty_val = None

        if from_branch_id not in valid_branch_ids or part_name not in part_names or not qty_val or qty_val <= 0:
            flash("Please choose a valid branch, part, and positive quantity.", "error")
            cur.close()
            conn.close()
            return render_template(
                "request_transfer.html",
                other_branches=other_branches,
                part_names=part_names,
            )

        cur2 = conn.cursor()
        cur2.execute(
            "INSERT INTO stock_transfers (from_branch_id, to_branch_id, part_name, quantity, "
            "status, requested_by) VALUES (%s,%s,%s,%s,'Requested',%s)",
            (from_branch_id, my_branch_id, part_name, qty_val, session["user_id"]),
        )
        conn.commit()
        audit.log_action(
            "REQUEST_TRANSFER",
            f"Requested {qty_val}x '{part_name}' from branch_id {from_branch_id} to branch_id {my_branch_id}",
        )
        cur2.close()
        cur.close()
        conn.close()
        flash("Stock transfer requested. Waiting for approval from the sending branch.", "success")
        return redirect(url_for("stock_transfers"))

    cur.close()
    conn.close()
    return render_template(
        "request_transfer.html",
        other_branches=other_branches,
        part_names=part_names,
    )


@app.route("/stock-transfers/approve/<int:transfer_id>", methods=["POST"])
@role_required("branch_admin")
def approve_stock_transfer(transfer_id):
    my_branch_id = session["branch_id"]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT * FROM stock_transfers WHERE transfer_id = %s AND from_branch_id = %s "
        "AND status = 'Requested'",
        (transfer_id, my_branch_id),
    )
    transfer = cur.fetchone()

    if not transfer:
        cur.close()
        conn.close()
        flash("Transfer not found, already processed, or not from your branch.", "error")
        return redirect(url_for("stock_transfers"))

    cur.execute(
        "SELECT quantity FROM spare_parts WHERE branch_id = %s AND part_name = %s",
        (my_branch_id, transfer["part_name"]),
    )
    stock_row = cur.fetchone()

    if not stock_row or stock_row["quantity"] < transfer["quantity"]:
        cur.close()
        conn.close()
        flash("Not enough stock to approve this transfer.", "error")
        return redirect(url_for("stock_transfers"))

    cur2 = None
    try:
        cur2 = conn.cursor()
        cur2.execute(
            "UPDATE spare_parts SET quantity = quantity - %s "
            "WHERE branch_id = %s AND part_name = %s",
            (transfer["quantity"], my_branch_id, transfer["part_name"]),
        )
        cur2.execute(
            "INSERT INTO spare_parts (branch_id, part_name, quantity, unit_cost) "
            "VALUES (%s, %s, %s, 0) "
            "ON DUPLICATE KEY UPDATE quantity = quantity + VALUES(quantity)",
            (transfer["to_branch_id"], transfer["part_name"], transfer["quantity"]),
        )
        cur2.execute(
            "UPDATE stock_transfers SET status = 'Completed', approved_by = %s "
            "WHERE transfer_id = %s",
            (session["user_id"], transfer_id),
        )
        conn.commit()
        audit.log_action(
            "APPROVE_TRANSFER",
            f"Approved transfer #{transfer_id}: {transfer['quantity']}x '{transfer['part_name']}' "
            f"to branch_id {transfer['to_branch_id']}",
        )
        flash("Transfer approved and stock moved.", "success")
    except mysql.connector.Error as e:
        conn.rollback()
        audit.log_action("APPROVE_TRANSFER", f"Transfer #{transfer_id} failed: {e}", "FAILED")
        flash(f"Transfer failed and was rolled back: {e}", "error")
    finally:
        if cur2:
            cur2.close()
        cur.close()
        conn.close()

    return redirect(url_for("stock_transfers"))


@app.route("/stock-transfers/reject/<int:transfer_id>", methods=["POST"])
@role_required("branch_admin")
def reject_stock_transfer(transfer_id):
    my_branch_id = session["branch_id"]
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE stock_transfers SET status = 'Rejected' "
        "WHERE transfer_id = %s AND from_branch_id = %s AND status = 'Requested'",
        (transfer_id, my_branch_id),
    )
    conn.commit()
    affected = cur.rowcount
    cur.close()
    conn.close()
    if affected:
        audit.log_action("REJECT_TRANSFER", f"Rejected transfer #{transfer_id}")
        flash("Transfer rejected.", "success")
    else:
        flash("Transfer not found or already processed.", "error")
    return redirect(url_for("stock_transfers"))


# ---------------------------------------------------------------
# Reports & CSV Export
# ---------------------------------------------------------------
def _gather_report_data(cur, is_super, branch_id):
    """Shared parameterized report aggregation used by both /reports and /reports/export.csv."""
    # 1. Complaints per department
    query1 = (
        "SELECT d.dept_name, COUNT(c.complaint_id) AS total "
        "FROM departments d "
        "LEFT JOIN categories cat ON cat.dept_id = d.dept_id "
        "LEFT JOIN complaints c ON c.category_id = cat.category_id"
    )
    params1 = []
    if not is_super:
        query1 += " AND c.branch_id = %s"
        params1.append(branch_id)
    query1 += " GROUP BY d.dept_name ORDER BY d.dept_name"
    cur.execute(query1, tuple(params1))
    complaints_per_dept = cur.fetchall()

    # 2. Average resolution time (in hours) & overall complaint totals
    query2 = (
        "SELECT "
        "  COUNT(*) AS total_complaints, "
        "  COALESCE(SUM(CASE WHEN status = 'Open' THEN 1 ELSE 0 END), 0) AS open_count, "
        "  COALESCE(SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END), 0) AS in_progress_count, "
        "  COALESCE(SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END), 0) AS resolved_count, "
        "  AVG(CASE WHEN status = 'Resolved' AND resolved_at IS NOT NULL "
        "      THEN TIMESTAMPDIFF(HOUR, created_at, resolved_at) END) AS avg_hours "
        "FROM complaints"
    )
    params2 = []
    if not is_super:
        query2 += " WHERE branch_id = %s"
        params2.append(branch_id)
    cur.execute(query2, tuple(params2))
    agg_row = cur.fetchone() or {}
    avg_resolution_hours = (
        round(float(agg_row["avg_hours"]), 1) if agg_row.get("avg_hours") is not None else None
    )

    # 3. Costs per branch
    if is_super:
        cur.execute(
            "SELECT b.branch_name, COALESCE(SUM(rc.amount), 0) AS total_cost "
            "FROM branches b LEFT JOIN repair_costs rc ON rc.branch_id = b.branch_id "
            "GROUP BY b.branch_name ORDER BY b.branch_name"
        )
    else:
        cur.execute(
            "SELECT b.branch_name, COALESCE(SUM(rc.amount), 0) AS total_cost "
            "FROM branches b LEFT JOIN repair_costs rc ON rc.branch_id = b.branch_id "
            "WHERE b.branch_id = %s GROUP BY b.branch_name",
            (branch_id,),
        )
    costs_per_branch = cur.fetchall()

    # 4. Priority breakdown for Chart.js
    query4 = "SELECT priority, COUNT(*) AS total FROM complaints"
    params4 = []
    if not is_super:
        query4 += " WHERE branch_id = %s"
        params4.append(branch_id)
    query4 += " GROUP BY priority"
    cur.execute(query4, tuple(params4))
    prio_map = {r["priority"]: int(r["total"]) for r in cur.fetchall()}
    priority_breakdown = [
        {"priority": p, "total": prio_map.get(p, 0)}
        for p in ("Low", "Medium", "High", "Critical")
    ]

    return {
        "complaints_per_dept": complaints_per_dept,
        "avg_resolution_hours": avg_resolution_hours,
        "costs_per_branch": costs_per_branch,
        "priority_breakdown": priority_breakdown,
        "total_complaints": int(agg_row.get("total_complaints") or 0),
        "status_breakdown": {
            "Open": int(agg_row.get("open_count") or 0),
            "In Progress": int(agg_row.get("in_progress_count") or 0),
            "Resolved": int(agg_row.get("resolved_count") or 0),
        },
        "total_repair_cost": sum(float(r["total_cost"] or 0) for r in costs_per_branch),
    }


@app.route("/reports")
@role_required("branch_admin", "super_admin")
def reports():
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    is_super = session["role"] == "super_admin"
    branch_id = None if is_super else session["branch_id"]

    data = _gather_report_data(cur, is_super, branch_id)
    cur.close()
    conn.close()

    return render_template(
        "reports.html",
        complaints_per_dept=data["complaints_per_dept"],
        avg_resolution_hours=data["avg_resolution_hours"],
        costs_per_branch=data["costs_per_branch"],
        priority_breakdown=data["priority_breakdown"],
        status_breakdown=data["status_breakdown"],
        total_complaints=data["total_complaints"],
        total_repair_cost=data["total_repair_cost"],
        is_super=is_super,
    )


@app.route("/reports/export.csv")
@role_required("branch_admin", "super_admin")
def export_reports_csv():
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    is_super = session["role"] == "super_admin"
    branch_id = None if is_super else session["branch_id"]

    data = _gather_report_data(cur, is_super, branch_id)
    cur.close()
    conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)

    writer.writerow(["Multi-Campus Complaint & Maintenance Report"])
    writer.writerow(["Generated At", datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
    writer.writerow(["Scope", "All Campuses" if is_super else f"Branch #{branch_id}"])
    writer.writerow([])

    writer.writerow(["Summary Metric", "Value"])
    writer.writerow(["Total Complaints", data["total_complaints"]])
    writer.writerow(["Open", data["status_breakdown"]["Open"]])
    writer.writerow(["In Progress", data["status_breakdown"]["In Progress"]])
    writer.writerow(["Resolved", data["status_breakdown"]["Resolved"]])
    writer.writerow([
        "Average Resolution Time (Hours)",
        data["avg_resolution_hours"] if data["avg_resolution_hours"] is not None else "N/A",
    ])
    writer.writerow(["Total Repair Cost (Rs.)", f"{data['total_repair_cost']:.2f}"])
    writer.writerow([])

    writer.writerow(["Department", "Total Complaints"])
    for row in data["complaints_per_dept"]:
        writer.writerow([sanitize_csv_cell(row["dept_name"]), int(row["total"])])
    writer.writerow([])

    writer.writerow(["Priority", "Total Complaints"])
    for row in data["priority_breakdown"]:
        writer.writerow([sanitize_csv_cell(row["priority"]), int(row["total"])])
    writer.writerow([])

    writer.writerow(["Campus / Branch", "Total Repair Cost (Rs.)"])
    for row in data["costs_per_branch"]:
        writer.writerow([sanitize_csv_cell(row["branch_name"]), f"{float(row['total_cost']):.2f}"])

    audit.log_action(
        "EXPORT_REPORT",
        f"Exported CSV report ({'all branches' if is_super else f'branch_id {branch_id}'})",
    )

    filename = f"campus_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        buf.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------
# Audit Logs (Super Admin only — logs cannot be edited/deleted by anyone)
# ---------------------------------------------------------------
@app.route("/logs")
@role_required("super_admin")
def view_logs():
    page = parse_page_arg("page", 1)
    per_page = 25
    status_filter = request.args.get("status", "").strip()
    if status_filter not in ("SUCCESS", "FAILED"):
        status_filter = ""

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    count_sql = "SELECT COUNT(*) AS cnt FROM audit_logs"
    count_params = []
    if status_filter:
        count_sql += " WHERE status = %s"
        count_params.append(status_filter)
    cur.execute(count_sql, tuple(count_params))
    pagination = build_pagination(cur.fetchone()["cnt"], page, per_page)

    list_sql = (
        "SELECT l.log_id, l.log_time, l.username, b.branch_name, l.action, "
        "l.details, l.ip_address, l.status "
        "FROM audit_logs l LEFT JOIN branches b ON l.branch_id = b.branch_id"
    )
    list_params = []
    if status_filter:
        list_sql += " WHERE l.status = %s"
        list_params.append(status_filter)
    list_sql += " ORDER BY l.log_time DESC LIMIT %s OFFSET %s"
    list_params.extend([pagination["per_page"], pagination["offset"]])

    cur.execute(list_sql, tuple(list_params))
    logs = cur.fetchall()
    cur.close()
    conn.close()
    return render_template(
        "logs.html",
        logs=logs,
        pagination=pagination,
        status_filter=status_filter,
    )


# ---------------------------------------------------------------
# Backup and Restore (Super Admin only)
# ---------------------------------------------------------------
@app.route("/backups")
@role_required("super_admin")
def backups_page():
    backups = backup.list_backups()
    return render_template("backups.html", backups=backups)


@app.route("/backups/create", methods=["POST"])
@role_required("super_admin")
def create_backup_route():
    success, message = backup.create_backup(backup_type="Manual", created_by=session["username"])
    if success:
        audit.log_action("BACKUP", message, "SUCCESS")
        flash(message, "success")
    else:
        audit.log_action("BACKUP", message, "FAILED")
        flash(message, "error")
    return redirect(url_for("backups_page"))


@app.route("/backups/restore/<file_name>", methods=["POST"])
@role_required("super_admin")
def restore_backup_route(file_name):
    success, message = backup.restore_backup(file_name)
    if success:
        audit.log_action("RESTORE", f"Restored from {file_name}", "SUCCESS")
        flash(message, "success")
    else:
        audit.log_action("RESTORE", f"Failed to restore from {file_name}: {message}", "FAILED")
        flash(message, "error")
    return redirect(url_for("backups_page"))


if __name__ == "__main__":
    escalation.start_background_escalation(interval_seconds=60)
    backup.start_daily_backup()
    app.run(debug=True)

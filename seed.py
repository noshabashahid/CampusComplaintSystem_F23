"""
seed.py - fills the database with DUMMY data for 3 branches.
Run once after schema.sql:   python seed.py
"""
import random
from datetime import datetime, timedelta

import mysql.connector
from werkzeug.security import generate_password_hash

from config import DB_CONFIG

random.seed(42)


def h(password):
    """Hash a password (we never store plain text)."""
    return generate_password_hash(password, method="pbkdf2:sha256")


conn = mysql.connector.connect(**DB_CONFIG)
cur = conn.cursor()


cur.execute("SELECT COUNT(*) FROM branches")
if cur.fetchone()[0] > 0:
    print("Database already has data. To start fresh, run schema.sql again.")
    raise SystemExit

now = datetime.now()
print("Seeding database... this takes about 20 seconds (password hashing).")

# ---------------- Branches ----------------
BRANCHES = [
    ("Main Campus",  "Islamabad", "H-12, Islamabad",         "isb"),
    ("City Campus",  "Lahore",    "Gulberg, Lahore",         "lhr"),
    ("North Campus", "Peshawar",  "University Town, Peshawar", "pwr"),
]
branch_id = {}
for name, city, addr, code in BRANCHES:
    cur.execute("INSERT INTO branches (branch_name, city, address) VALUES (%s,%s,%s)",
                (name, city, addr))
    branch_id[code] = cur.lastrowid

# ---------------- Departments and categories ----------------
DEPTS = ["IT Services", "Electrical", "Hostel Management",
         "Lab Maintenance", "Civil and Plumbing"]
dept_id = {}
for d in DEPTS:
    cur.execute("INSERT INTO departments (dept_name) VALUES (%s)", (d,))
    dept_id[d] = cur.lastrowid

CATS = [
    ("Wi-Fi / Internet",  "IT Services",        2),
    ("AC / Cooling",      "Electrical",         3),
    ("Electrical Fault",  "Electrical",         2),
    ("Hostel Room Issue", "Hostel Management",  3),
    ("Lab Equipment",     "Lab Maintenance",    4),
    ("Plumbing / Water",  "Civil and Plumbing", 2),
]
cat_id, cat_dept = {}, {}
for cname, dname, days in CATS:
    cur.execute("INSERT INTO categories (category_name, dept_id, escalation_days) "
                "VALUES (%s,%s,%s)", (cname, dept_id[dname], days))
    cat_id[cname] = cur.lastrowid
    cat_dept[cname] = dname

# ---------------- Super Admin ----------------
cur.execute("INSERT INTO users (branch_id, username, password_hash, full_name, email, role) "
            "VALUES (NULL,%s,%s,%s,%s,'super_admin')",
            ("superadmin", h("Super@123"), "Super Administrator", "superadmin@campus.edu"))

# ---------------- Per-branch users ----------------
FIRST = ["Usman", "Hina", "Bilal", "Kashif", "Sadia", "Imran", "Farah",
         "Naveed", "Zubair", "Rashid", "Ayesha", "Tariq", "Nida", "Faisal", "Mehwish"]
LAST = ["Khan", "Malik", "Ahmed", "Raza", "Shah", "Ali", "Butt"]
STUDENT_NAMES = ["Ali Hassan", "Sara Khan", "Ahmed Raza", "Ayesha Siddiqui",
                 "Hamza Butt", "Maryam Zahid", "Fahad Nadeem", "Noor Fatima",
                 "Daniyal Iqbal", "Zainab Tariq", "Hassan Mirza", "Iqra Aslam"]
STAFF_PLAN = [("IT Services", 2), ("Electrical", 2), ("Hostel Management", 1),
              ("Lab Maintenance", 1), ("Civil and Plumbing", 1)]

admin_ids = {}
students = {}
staff_pool = {}      # (branch code, dept name) -> [staff ids]
load = {}            # staff id -> number of unresolved complaints
n = 0

for b_index, (name, city, addr, code) in enumerate(BRANCHES):
    bid = branch_id[code]

    # Branch Admin
    cur.execute("INSERT INTO users (branch_id, username, password_hash, full_name, email, role) "
                "VALUES (%s,%s,%s,%s,%s,'branch_admin')",
                (bid, f"admin_{code}", h("Admin@123"), f"{city} Campus Admin",
                 f"admin_{code}@campus.edu"))
    admin_ids[code] = cur.lastrowid

    # Staff
    for dname, count in STAFF_PLAN:
        staff_pool[(code, dname)] = []
        for k in range(1, count + 1):
            n += 1
            full = f"{FIRST[n % len(FIRST)]} {LAST[n % len(LAST)]}"
            uname = f"staff_{code}_{dname.split()[0].lower()}{k}"
            cur.execute("INSERT INTO users (branch_id, username, password_hash, full_name, "
                        "email, role, dept_id) VALUES (%s,%s,%s,%s,%s,'staff',%s)",
                        (bid, uname, h("Staff@123"), full, f"{uname}@campus.edu",
                         dept_id[dname]))
            sid = cur.lastrowid
            staff_pool[(code, dname)].append(sid)
            load[sid] = 0

    # Students
    students[code] = []
    for k in range(1, 5):
        full = STUDENT_NAMES[b_index * 4 + (k - 1)]
        uname = f"student_{code}{k}"
        cur.execute("INSERT INTO users (branch_id, username, password_hash, full_name, "
                    "email, role, reg_no) VALUES (%s,%s,%s,%s,%s,'student',%s)",
                    (bid, uname, h("Student@123"), full, f"{uname}@student.edu",
                     f"2023-{code.upper()}-{k:03d}"))
        students[code].append(cur.lastrowid)

# ---------------- Complaints (with auto-assignment to least busy staff) ----------------
TITLES = {
    "Wi-Fi / Internet":  [("Wi-Fi not working", "Library"), ("Very slow internet", "Hostel Block B")],
    "AC / Cooling":      [("AC not cooling", "Classroom 204"), ("AC dripping water", "Hostel Room 12")],
    "Electrical Fault":  [("Sparking socket", "Corridor B"), ("Flickering lights", "Lecture Hall 1")],
    "Hostel Room Issue": [("Broken window latch", "Hostel Room 21"), ("Ceiling fan not working", "Hostel Room 8")],
    "Lab Equipment":     [("Projector not working", "Computer Lab 3"), ("Lab PCs freezing", "Computer Lab 1")],
    "Plumbing / Water":  [("Water leakage in washroom", "Washroom 2"), ("Overflowing drain", "Main Gate")],
}
PRIORITIES = ["Low", "Medium", "High", "Critical"]

for name, city, addr, code in BRANCHES:
    bid = branch_id[code]
    for _ in range(10):
        cname = random.choice(list(cat_id))
        title, loc = random.choice(TITLES[cname])
        student = random.choice(students[code])
        days_ago = random.randint(0, 14)
        created = now - timedelta(days=days_ago, hours=random.randint(0, 8))

        if days_ago >= 8:
            status = "Resolved"
        elif days_ago >= 4:
            status = random.choice(["In Progress", "Open"])
        else:
            status = "Open"

        pool = staff_pool[(code, cat_dept[cname])]
        staff = min(pool, key=lambda s: load[s])      # least busy staff member

        resolved_at, notes = None, None
        if status == "Resolved":
            resolved_at = created + timedelta(hours=random.randint(6, 96))
            notes = "Issue fixed by the maintenance team."
        else:
            load[staff] += 1

        cur.execute(
            "INSERT INTO complaints (branch_id, student_id, category_id, title, description, "
            "location, priority, status, assigned_staff_id, created_at, resolved_at, "
            "resolution_notes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (bid, student, cat_id[cname], title, f"{title} reported at {loc}.", loc,
             random.choice(PRIORITIES), status, staff, created, resolved_at, notes))
        complaint_id = cur.lastrowid

        if status == "Resolved":
            cur.execute(
                "INSERT INTO repair_costs (branch_id, complaint_id, description, amount, "
                "recorded_by) VALUES (%s,%s,%s,%s,%s)",
                (bid, complaint_id, "Parts and labour", random.randint(500, 8000),
                 admin_ids[code]))

# ---------------- Spare parts per branch ----------------
PARTS = [("Wi-Fi Router", 5000), ("AC Gas Cylinder", 8500), ("LED Tube Light", 450),
         ("Tap Washer Set", 300), ("Projector Lamp", 12000), ("Extension Cable", 650)]
for name, city, addr, code in BRANCHES:
    for pname, cost in PARTS:
        cur.execute("INSERT INTO spare_parts (branch_id, part_name, quantity, unit_cost) "
                    "VALUES (%s,%s,%s,%s)",
                    (branch_id[code], pname, random.randint(4, 25), cost))

# ---------------- One sample stock transfer ----------------
cur.execute("INSERT INTO stock_transfers (from_branch_id, to_branch_id, part_name, quantity, "
            "status, requested_by, approved_by) VALUES (%s,%s,%s,%s,'Completed',%s,%s)",
            (branch_id["isb"], branch_id["lhr"], "Wi-Fi Router", 2,
             admin_ids["lhr"], admin_ids["isb"]))

# ---------------- First log entry ----------------
cur.execute("INSERT INTO audit_logs (username, action, details, ip_address, status) "
            "VALUES ('system','DATABASE_SEEDED','Dummy data for 3 branches loaded',"
            "'127.0.0.1','SUCCESS')")

conn.commit()
cur.close()
conn.close()

print("\nDone! Dummy data is ready.\n")
print("TEST LOGINS (all dummy):")
print("  Super Admin   : superadmin     / Super@123")
print("  Branch Admin  : admin_isb      / Admin@123   (also admin_lhr, admin_pwr)")
print("  Staff         : staff_isb_it1  / Staff@123")
print("  Student       : student_isb1   / Student@123 (also student_lhr1, student_pwr1)")

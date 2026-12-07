# Multi-Campus University Complaint and Maintenance System

**Group:** [Your Group Number and Names]
**Course:** Enterprise Systems, BSIT F23
**Base System:** Single-campus complaint system → converted to multi-campus enterprise system

## What This System Does
Students across 3 campuses (Islamabad, Lahore, Peshawar) submit complaints (Wi-Fi, AC, hostel,
labs, etc.) which are auto-assigned to the least-busy staff member in the right department and
branch. Complaints escalate in priority if left unresolved too long. Two new enterprise modules
were added: Repair Costs (finance) and Spare Parts Stock with cross-campus Stock Transfers.

## Technology
- Python 3.13, Flask
- MySQL 8.0
- Runs entirely locally (no cloud)

## How to Run
1. Install MySQL Server + MySQL Workbench, Python 3.x, and VS Code.
2. Create folder `C:\CampusProject` and copy all project files into it.
3. Open a terminal in that folder and run:
pip install flask mysql-connector-python werkzeug flask-wtf requests

4. Open MySQL Workbench, connect as root, run `schema.sql` (File → Open SQL Script → Execute).
5. In the terminal, run:

python seed.py

Wait ~20 seconds. This creates 3 branches with dummy complaints, staff, students, and admins.
6. Edit `config.py`: set `MYSQL_ROOT_PASSWORD` to your actual MySQL root password.
7. Run the app:

python app.py

8. Open a browser to `http://127.0.0.1:5000`

## Test Logins (all dummy / development only)

| Role | Username | Password |
|---|---|---|
| Super Admin | superadmin | Super@123 |
| Branch Admin (Islamabad) | admin_isb | Admin@123 |
| Branch Admin (Lahore) | admin_lhr | Admin@123 |
| Branch Admin (Peshawar) | admin_pwr | Admin@123 |
| Staff (IT, Islamabad) | staff_isb_it1 | Staff@123 |
| Student (Islamabad) | student_isb1 | Student@123 |
| Student (Lahore) | student_lhr1 | Student@123 |
| Student (Peshawar) | student_pwr1 | Student@123 |

## Modules
1. Branches, Admins, Users (role-based, branch-isolated via session)
2. Complaints (auto-assignment, status tracking, priority escalation)
3. Repair Costs (new - Finance module)
4. Spare Parts + Stock Transfer between campuses (new - uses DB transactions)
5. Reports (complaints per department, average resolution time, costs per branch)
6. Audit Logs (tamper-proof via DB trigger, Super Admin only)
7. Backup/Restore (mysqldump-based, stored outside the project folder)
8. Security (hashed passwords, parameterized SQL, CSRF tokens, login lockout, Jinja autoescape)

## Attacking System
See `attacker/attack_tests.py` and `attacker/attacker_report_template.md` /
`attacker/defender_report_template.md`. Tested only against our own local system
(http://127.0.0.1:5000) using dummy data, per course PDF rules.

## Folder Structure

CampusProject/
├── app.py
├── config.py
├── db.py
├── escalation.py
├── audit.py
├── backup.py
├── schema.sql
├── seed.py
├── templates/
│ └── (all .html files)
├── attacker/
│ ├── attack_tests.py
│ ├── attacker_report_template.md
│ └── defender_report_template.md
├── screenshots/
├── ER_Diagram.png
└── README.md
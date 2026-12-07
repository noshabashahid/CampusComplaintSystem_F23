"""
attack_tests.py - authorized security testing of OUR OWN system only.

RULES (per course PDF):
- Run this ONLY against http://127.0.0.1:5000 (our own local system).
- Use ONLY the dummy test accounts already seeded by seed.py.
- Do NOT run this against any other group's system, the internet,
  or any real server. Doing so without permission is a crime under
  Pakistan's PECA 2016.

Run with:   python attack_tests.py
(Make sure `python app.py` is running in another terminal first.)
"""
import requests

BASE_URL = "http://127.0.0.1:5000"


def banner(title):
    print("\n" + "=" * 60)
    print(title)
    print("=" * 60)


# ---------------------------------------------------------------
# ATTACK 1: Password guessing (brute force)
# ---------------------------------------------------------------
def attack_password_guessing():
    banner("ATTACK 1: Password Guessing (Brute Force)")
    target_username = "student_isb1"
    guesses = ["123456", "password", "admin123", "Student@123", "qwerty"]

    session = requests.Session()
    for guess in guesses:
        resp = session.post(
            f"{BASE_URL}/login",
            data={"username": target_username, "password": guess},
            allow_redirects=False
        )
        success = resp.status_code in (302, 303)
        print(f"  Tried '{guess}' -> {'SUCCESS' if success else 'failed'}")
        if success:
            print(f"  [!] Password guessed: '{guess}'")
            return
        if "locked" in resp.text.lower():
            print("  [+] DEFENSE WORKED: account lockout triggered before password was found.")
            return
    print("  [+] DEFENSE WORKED: none of the common passwords worked within the attempt limit.")


# ---------------------------------------------------------------
# ATTACK 2: SQL Injection on the login form
# ---------------------------------------------------------------
def attack_sql_injection():
    banner("ATTACK 2: SQL Injection on Login Form")
    payloads = [
        "' OR '1'='1",
        "' OR '1'='1' -- ",
        "admin' --",
        "' UNION SELECT 1,1,1,1,1,1,1,1,1,1,1,1,1,1 -- ",
    ]

    session = requests.Session()
    for payload in payloads:
        resp = session.post(
            f"{BASE_URL}/login",
            data={"username": payload, "password": "anything"},
            allow_redirects=False
        )
        success = resp.status_code in (302, 303)
        print(f"  Payload: {payload!r:55} -> {'LOGGED IN (VULNERABLE)' if success else 'blocked'}")
    print("  [+] DEFENSE CHECK: if all show 'blocked', parameterized queries stopped the injection.")


# ---------------------------------------------------------------
# ATTACK 3: XSS via complaint submission
# ---------------------------------------------------------------
def attack_xss():
    banner("ATTACK 3: Cross-Site Scripting (XSS) via Complaint Title")
    session = requests.Session()

    # Log in as a real (dummy) student first
    session.post(f"{BASE_URL}/login", data={"username": "student_isb1", "password": "Student@123"})

    xss_payload = "<script>alert('XSS-TEST')</script>"
    resp = session.post(
        f"{BASE_URL}/student/submit",
        data={
            "category_id": "1",
            "title": xss_payload,
            "description": "Testing XSS",
            "location": "Test Lab"
        },
        allow_redirects=True
    )

    check = session.get(f"{BASE_URL}/student")
    if "<script>alert('XSS-TEST')</script>" in check.text:
        print("  [!] VULNERABLE: raw <script> tag appears unescaped in the page.")
    elif "&lt;script&gt;" in check.text:
        print("  [+] DEFENSE WORKED: Jinja autoescape converted it to harmless text (&lt;script&gt;).")
    else:
        print("  [?] Could not find the submitted complaint - check manually.")


# ---------------------------------------------------------------
# ATTACK 4: Cross-branch data access (changing IDs in the URL)
# ---------------------------------------------------------------
def attack_branch_tampering():
    banner("ATTACK 4: Cross-Branch Data Access (ID Tampering)")
    session = requests.Session()

    # Log in as Islamabad's branch admin
    session.post(f"{BASE_URL}/login", data={"username": "admin_isb", "password": "Admin@123"})

    # Try to view/update a complaint that belongs to a DIFFERENT branch
    # by guessing a complaint_id that likely belongs to Lahore or Peshawar.
    tampered_ids_tried = []
    found_other_branch_data = False

    for complaint_id in range(1, 31):  # seed.py creates 30 complaints total (10 per branch)
        resp = session.get(f"{BASE_URL}/staff/update/{complaint_id}", allow_redirects=False)
        tampered_ids_tried.append(complaint_id)
        if resp.status_code == 200:
            found_other_branch_data = True
            print(f"  [!] VULNERABLE: complaint #{complaint_id} was accessible (should be blocked - wrong role/branch).")

    if not found_other_branch_data:
        print(f"  [+] DEFENSE WORKED: all {len(tampered_ids_tried)} attempts were blocked "
              f"(role_required + branch_id from session, not URL).")


if __name__ == "__main__":
    print("Starting authorized attack tests against OUR OWN system (127.0.0.1 only).")
    attack_password_guessing()
    attack_sql_injection()
    attack_xss()
    attack_branch_tampering()
    print("\nDone. See the Audit Logs page as superadmin to find these attempts in the logs.")
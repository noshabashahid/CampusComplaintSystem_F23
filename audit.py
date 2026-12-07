"""
audit.py - the one place that writes to audit_logs.
Every important action in the app calls log_action() so there is a
complete, tamper-proof trail (the DB trigger blocks edits/deletes of
this table, so once written, a log entry cannot be changed).
"""
from flask import request, session
from db import get_connection


def get_client_ip():
    """Works for direct access; also checks a proxy header just in case."""
    if request.headers.get("X-Forwarded-For"):
        return request.headers.get("X-Forwarded-For").split(",")[0].strip()
    return request.remote_addr or "unknown"


def log_action(action, details="", status="SUCCESS", user_id=None, username=None, branch_id=None):
    """
    Writes one row to audit_logs.
    If user_id / username / branch_id are not given, they are pulled from
    the current session automatically (covers most normal calls).
    """
    if user_id is None:
        user_id = session.get("user_id")
    if username is None:
        username = session.get("username")
    if branch_id is None:
        branch_id = session.get("branch_id")

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO audit_logs (user_id, username, branch_id, action, details, ip_address, status) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (user_id, username, branch_id, action, details, get_client_ip(), status)
    )
    conn.commit()
    cur.close()
    conn.close()
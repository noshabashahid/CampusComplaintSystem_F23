"""
escalation.py - automatic priority escalation.
Raises a complaint's priority one level when it has stayed open
longer than its category's escalation_days (compounding each level).
"""
import threading
import os
import time
from datetime import datetime

from db import get_connection

PRIORITY_ORDER = ["Low", "Medium", "High", "Critical"]


def escalate_overdue(branch_id=None):
    """
    Scans Open/In Progress complaints and bumps priority one level
    if overdue. Pass branch_id to limit to one branch, or None for all.
    Returns how many complaints were escalated.
    """
    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    query = (
        "SELECT c.complaint_id, c.priority, c.escalation_level, c.created_at, "
        "cat.escalation_days "
        "FROM complaints c "
        "JOIN categories cat ON c.category_id = cat.category_id "
        "WHERE c.status IN ('Open','In Progress')"
    )
    params = []
    if branch_id is not None:
        query += " AND c.branch_id = %s"
        params.append(branch_id)

    cur.execute(query, tuple(params))
    rows = cur.fetchall()

    now = datetime.now()
    escalated = 0
    update_cur = conn.cursor()

    for row in rows:
        threshold_days = row["escalation_days"] * (row["escalation_level"] + 1)
        age_days = (now - row["created_at"]).total_seconds() / 86400

        if age_days >= threshold_days:
            current_index = PRIORITY_ORDER.index(row["priority"])
            if current_index < len(PRIORITY_ORDER) - 1:
                new_priority = PRIORITY_ORDER[current_index + 1]
                update_cur.execute(
                    "UPDATE complaints SET priority = %s, escalation_level = escalation_level + 1 "
                    "WHERE complaint_id = %s",
                    (new_priority, row["complaint_id"])
                )
                escalated += 1

    update_cur.close()
    conn.commit()
    cur.close()
    conn.close()
    return escalated


def _background_loop(interval_seconds):
    while True:
        time.sleep(interval_seconds)
        try:
            count = escalate_overdue()
            if count:
                print(f"[Auto-escalation] {count} complaint(s) escalated.")
        except Exception as e:
            print(f"[Auto-escalation] error: {e}")


def start_background_escalation(interval_seconds=60):
    """
    Starts the automatic job in a background thread.
    interval_seconds=60 is shortened so you can SEE it work while testing;
    mention in your report that production would run this once every 24
    hours (same function, longer interval, or an OS scheduled task).
    """
    if os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return  # avoid double-start caused by Flask's debug reloader
    t = threading.Thread(target=_background_loop, args=(interval_seconds,), daemon=True)
    t.start()
    print(f"[Auto-escalation] background job started (every {interval_seconds}s).")
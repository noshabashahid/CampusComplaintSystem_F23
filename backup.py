"""
backup.py - creates MySQL backups using mysqldump, and restores them.
Backups are saved OUTSIDE the project folder so an attack on the project
can't destroy them too.
"""
import os
import subprocess
import threading
import time
from datetime import datetime

from config import MYSQLDUMP_PATH, MYSQL_PATH, BACKUP_DIR, MYSQL_ROOT_PASSWORD
from db import get_connection


def create_backup(backup_type="Manual", created_by="system"):
    """
    Runs mysqldump and saves a .sql file into BACKUP_DIR.
    Records the backup in backups_log.
    Returns (success: bool, message: str).
    """
    os.makedirs(BACKUP_DIR, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_name = f"campus_complaints_{timestamp}.sql"
    file_path = os.path.join(BACKUP_DIR, file_name)

    command = [
        MYSQLDUMP_PATH,
        "-u", "root",
        f"-p{MYSQL_ROOT_PASSWORD}",
        "--routines", "--triggers",
        "campus_complaints"
    ]

    try:
        with open(file_path, "w", encoding="utf-8") as f:
            result = subprocess.run(command, stdout=f, stderr=subprocess.PIPE, text=True)

        if result.returncode != 0:
            if os.path.exists(file_path):
                os.remove(file_path)
            return False, f"mysqldump failed: {result.stderr.strip()}"

        size_kb = os.path.getsize(file_path) // 1024

        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO backups_log (file_name, backup_type, created_by, size_kb) "
            "VALUES (%s,%s,%s,%s)",
            (file_name, backup_type, created_by, size_kb)
        )
        conn.commit()
        cur.close()
        conn.close()

        return True, f"Backup saved: {file_name} ({size_kb} KB)"

    except FileNotFoundError:
        return False, f"mysqldump.exe not found at {MYSQLDUMP_PATH}. Check config.py."
    except Exception as e:
        return False, f"Backup failed: {e}"


def list_backups():
    """Returns backup records from backups_log, newest first, only for files that still exist on disk."""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM backups_log ORDER BY backup_time DESC")
    rows = cur.fetchall()
    cur.close()
    conn.close()

    for row in rows:
        row["exists_on_disk"] = os.path.exists(os.path.join(BACKUP_DIR, row["file_name"]))
    return rows


def restore_backup(file_name):
    """
    Restores the database from a .sql file in BACKUP_DIR using the mysql
    client. Audit logs survive because audit_logs is included in the dump
    (mysqldump captured it at backup time) - restoring just brings the
    database, including audit_logs, back to that point in time.
    Returns (success: bool, message: str).
    """
    file_path = os.path.join(BACKUP_DIR, file_name)
    if not os.path.exists(file_path):
        return False, f"Backup file not found: {file_name}"

    command = [
        MYSQL_PATH,
        "-u", "root",
        f"-p{MYSQL_ROOT_PASSWORD}",
        "campus_complaints"
    ]

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            result = subprocess.run(command, stdin=f, stderr=subprocess.PIPE, text=True)

        if result.returncode != 0:
            return False, f"Restore failed: {result.stderr.strip()}"

        return True, f"Database restored from {file_name}"

    except FileNotFoundError:
        return False, f"mysql.exe not found at {MYSQL_PATH}. Check config.py."
    except Exception as e:
        return False, f"Restore failed: {e}"


def _daily_backup_loop():
    while True:
        now = datetime.now()
        # sleep until 2:00 AM each day (demo note: for testing, we also
        # support a short interval - see start_daily_backup below)
        seconds_until_2am = ((24 - now.hour + 2) % 24) * 3600 - now.minute * 60 - now.second
        if seconds_until_2am <= 0:
            seconds_until_2am += 86400
        time.sleep(seconds_until_2am)
        success, msg = create_backup(backup_type="Automatic", created_by="system")
        print(f"[Auto-backup] {msg}")


def start_daily_backup():
    """Starts the automatic daily backup in a background thread."""
    if os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    t = threading.Thread(target=_daily_backup_loop, daemon=True)
    t.start()
    print("[Auto-backup] background job started (runs once daily at 2:00 AM).")
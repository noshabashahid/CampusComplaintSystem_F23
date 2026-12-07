"""
config.py - central settings for the Flask app.
"""

DB_CONFIG = dict(
    host="localhost",
    user="complaint_app",
    password="your-db-password-here",
    database="campus_complaints"
)

# Used to sign session cookies (Stage 6 - real random key, not a guessable default)
SECRET_KEY =  "generate-your-own-random-key-here"

# Stage 5 - backup settings
MYSQLDUMP_PATH = r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe"
MYSQL_PATH = r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
BACKUP_DIR = r"C:\CampusBackups"
MYSQL_ROOT_PASSWORD = "your-mysql-root-password-here"
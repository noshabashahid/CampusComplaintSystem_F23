"""
db.py - one place that opens MySQL connections.
Every route imports get_connection() from here instead of
writing its own connection code.
"""
import mysql.connector
from config import DB_CONFIG


def get_connection():
    return mysql.connector.connect(**DB_CONFIG)
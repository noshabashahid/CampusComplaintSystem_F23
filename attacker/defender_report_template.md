# Defender Report

**Group:** [Your Group Number]
**System:** Multi-Campus University Complaint and Maintenance System
**Date/Time Attack Was Detected:** [Fill in after the real attack happens]

## How the Attack Was Found in the Logs

1. [Describe - e.g. "Multiple FAILED login entries appeared in Audit Logs within a short time window, all for username 'X', from IP address 'Y'."]
2. [Screenshot of the relevant Audit Logs rows]
3. [Any other signs noticed - e.g. unusual complaint titles, unexpected branch access attempts]

## What the Attack Tried To Do

[Summarize based on the logs - password guessing? SQL injection in a specific field? etc.]

## How the System Defended Itself

- **Password guessing:** [e.g. "Account locked after 5 failed attempts for 15 minutes, per users.failed_attempts / locked_until."]
- **SQL injection:** [e.g. "All queries use parameterized %s placeholders - injected SQL was treated as plain text, never executed."]
- **XSS:** [e.g. "Jinja autoescape converted script tags to harmless text automatically."]
- **Cross-branch access:** [e.g. "branch_id is always read from the server-side session, never from the URL or form, so IDs could not be tampered with."]

## Data Recovery (if data was damaged or deleted)

1. [Which backup was used - file name and timestamp from backups_log]
2. [Steps taken to restore - Super Admin > Backups > Restore]
3. [Confirmation that data was successfully restored, and that Audit Logs survived the restore]

## Lessons Learned
[What this exercise taught your group about the importance of these specific defenses]
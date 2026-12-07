-- ============================================================
-- MULTI-CAMPUS COMPLAINT & MAINTENANCE SYSTEM
-- ENHANCEMENT MIGRATION SCRIPT (Non-Breaking / Additive Only)
-- ============================================================
-- Run this script once on the existing `campus_complaints` database
-- AFTER schema.sql and seed.py have already been executed.
-- It ONLY adds new tables, indexes, and least-privilege grants
-- without modifying or dropping any existing tables or data.
-- ============================================================

USE campus_complaints;

-- ---------- 1. NOTIFICATIONS TABLE ----------
-- Stores unread/read alerts for students (status updates, replies)
-- and staff (new complaint assignments, student follow-up notes).
CREATE TABLE IF NOT EXISTS notifications (
  notification_id INT AUTO_INCREMENT PRIMARY KEY,
  user_id         INT NOT NULL,
  branch_id       INT NULL,
  complaint_id    INT NULL,
  notif_type      ENUM('STATUS_CHANGE','NEW_ASSIGNMENT','ESCALATION','NEW_COMMENT') NOT NULL,
  title           VARCHAR(120) NOT NULL,
  message         VARCHAR(300) NOT NULL,
  is_read         TINYINT(1) NOT NULL DEFAULT 0,
  created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id)      REFERENCES users(user_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id)    REFERENCES branches(branch_id) ON DELETE SET NULL,
  FOREIGN KEY (complaint_id) REFERENCES complaints(complaint_id) ON DELETE CASCADE,
  INDEX idx_notif_user_read (user_id, is_read, created_at)
);

-- ---------- 2. COMPLAINT FOLLOW-UP COMMENTS TABLE ----------
-- Allows students to add follow-up notes to their own complaints,
-- and enables staff/admins in the same branch to post replies.
CREATE TABLE IF NOT EXISTS complaint_comments (
  comment_id    INT AUTO_INCREMENT PRIMARY KEY,
  complaint_id  INT NOT NULL,
  branch_id     INT NOT NULL,
  user_id       INT NOT NULL,
  comment_text  VARCHAR(1000) NOT NULL,
  created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (complaint_id) REFERENCES complaints(complaint_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id)    REFERENCES branches(branch_id),
  FOREIGN KEY (user_id)      REFERENCES users(user_id),
  INDEX idx_comments_complaint (complaint_id, created_at)
);

-- ---------- 3. LEAST-PRIVILEGE GRANTS FOR WEBSITE DB USER ----------
-- Keep 'complaint_app'@'localhost' limited to required operations.
-- Audit log triggers and table restrictions remain completely unchanged.
GRANT SELECT, INSERT, UPDATE ON campus_complaints.notifications      TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT         ON campus_complaints.complaint_comments TO 'complaint_app'@'localhost';
FLUSH PRIVILEGES;

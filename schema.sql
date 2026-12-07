-- ============================================================
-- MULTI-CAMPUS COMPLAINT & MAINTENANCE SYSTEM (MySQL)
-- Run in MySQL Workbench as root.
-- WARNING: running this again DELETES the old database and starts fresh.
-- ============================================================

DROP DATABASE IF EXISTS campus_complaints;
CREATE DATABASE campus_complaints CHARACTER SET utf8mb4;
USE campus_complaints;

-- ---------- 1. BRANCHES (the heart of the enterprise design) ----------
CREATE TABLE branches (
  branch_id    INT AUTO_INCREMENT PRIMARY KEY,
  branch_name  VARCHAR(80) NOT NULL UNIQUE,
  city         VARCHAR(50) NOT NULL,
  address      VARCHAR(150),
  is_active    TINYINT(1) NOT NULL DEFAULT 1,
  created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ---------- 2. DEPARTMENTS (shared by all branches) ----------
CREATE TABLE departments (
  dept_id    INT AUTO_INCREMENT PRIMARY KEY,
  dept_name  VARCHAR(50) NOT NULL UNIQUE
);

-- ---------- 3. CATEGORIES ----------
CREATE TABLE categories (
  category_id      INT AUTO_INCREMENT PRIMARY KEY,
  category_name    VARCHAR(50) NOT NULL UNIQUE,
  dept_id          INT NOT NULL,
  escalation_days  INT NOT NULL DEFAULT 3,
  FOREIGN KEY (dept_id) REFERENCES departments(dept_id)
);

-- ---------- 4. USERS (super admin, branch admin, staff, student) ----------
CREATE TABLE users (
  user_id          INT AUTO_INCREMENT PRIMARY KEY,
  branch_id        INT NULL,                       -- NULL only for the Super Admin
  username         VARCHAR(50) NOT NULL UNIQUE,
  password_hash    VARCHAR(255) NOT NULL,          -- never plain text
  full_name        VARCHAR(80) NOT NULL,
  email            VARCHAR(100),
  phone            VARCHAR(20),
  role             ENUM('super_admin','branch_admin','staff','student') NOT NULL,
  dept_id          INT NULL,                       -- only for staff
  reg_no           VARCHAR(30) NULL,               -- only for students
  is_active        TINYINT(1) NOT NULL DEFAULT 1,
  failed_attempts  INT NOT NULL DEFAULT 0,         -- for login lockout
  locked_until     DATETIME NULL,
  created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (branch_id) REFERENCES branches(branch_id),
  FOREIGN KEY (dept_id)   REFERENCES departments(dept_id),
  CONSTRAINT ck_user_branch CHECK (
    (role = 'super_admin' AND branch_id IS NULL) OR
    (role <> 'super_admin' AND branch_id IS NOT NULL)
  )
);

-- ---------- 5. COMPLAINTS ----------
CREATE TABLE complaints (
  complaint_id       INT AUTO_INCREMENT PRIMARY KEY,
  branch_id          INT NOT NULL,
  student_id         INT NOT NULL,
  category_id        INT NOT NULL,
  title              VARCHAR(100) NOT NULL,
  description        VARCHAR(1000),
  location           VARCHAR(100),
  priority           ENUM('Low','Medium','High','Critical') NOT NULL DEFAULT 'Medium',
  status             ENUM('Open','In Progress','Resolved') NOT NULL DEFAULT 'Open',
  assigned_staff_id  INT NULL,
  created_at         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  resolved_at        DATETIME NULL,
  resolution_notes   VARCHAR(500),
  escalation_level   INT NOT NULL DEFAULT 0,
  FOREIGN KEY (branch_id)         REFERENCES branches(branch_id),
  FOREIGN KEY (student_id)        REFERENCES users(user_id),
  FOREIGN KEY (category_id)       REFERENCES categories(category_id),
  FOREIGN KEY (assigned_staff_id) REFERENCES users(user_id)
);

-- ---------- 6. NEW MODULE 1: REPAIR COSTS (Finance) ----------
CREATE TABLE repair_costs (
  cost_id       INT AUTO_INCREMENT PRIMARY KEY,
  branch_id     INT NOT NULL,
  complaint_id  INT NOT NULL,
  description   VARCHAR(200),
  amount        DECIMAL(10,2) NOT NULL,
  recorded_by   INT NOT NULL,
  recorded_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (branch_id)    REFERENCES branches(branch_id),
  FOREIGN KEY (complaint_id) REFERENCES complaints(complaint_id),
  FOREIGN KEY (recorded_by)  REFERENCES users(user_id)
);

-- ---------- 7. NEW MODULE 2: SPARE PARTS STOCK ----------
CREATE TABLE spare_parts (
  part_id     INT AUTO_INCREMENT PRIMARY KEY,
  branch_id   INT NOT NULL,
  part_name   VARCHAR(80) NOT NULL,
  quantity    INT NOT NULL DEFAULT 0,
  unit_cost   DECIMAL(10,2) NOT NULL DEFAULT 0,
  UNIQUE (branch_id, part_name),
  FOREIGN KEY (branch_id) REFERENCES branches(branch_id),
  CONSTRAINT ck_part_qty CHECK (quantity >= 0)
);

-- ---------- 8. NEW MODULE 2 (continued): STOCK TRANSFERS BETWEEN BRANCHES ----------
CREATE TABLE stock_transfers (
  transfer_id     INT AUTO_INCREMENT PRIMARY KEY,
  from_branch_id  INT NOT NULL,
  to_branch_id    INT NOT NULL,
  part_name       VARCHAR(80) NOT NULL,
  quantity        INT NOT NULL,
  status          ENUM('Requested','Completed','Rejected') NOT NULL DEFAULT 'Requested',
  requested_by    INT NOT NULL,
  approved_by     INT NULL,
  requested_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (from_branch_id) REFERENCES branches(branch_id),
  FOREIGN KEY (to_branch_id)   REFERENCES branches(branch_id),
  FOREIGN KEY (requested_by)   REFERENCES users(user_id),
  FOREIGN KEY (approved_by)    REFERENCES users(user_id),
  CONSTRAINT ck_transfer_qty CHECK (quantity > 0),
  CONSTRAINT ck_transfer_diff CHECK (from_branch_id <> to_branch_id)
);

-- ---------- 9. AUDIT LOGS (cannot be edited or deleted) ----------
CREATE TABLE audit_logs (
  log_id      BIGINT AUTO_INCREMENT PRIMARY KEY,
  log_time    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  user_id     INT NULL,
  username    VARCHAR(50),
  branch_id   INT NULL,
  action      VARCHAR(50) NOT NULL,
  details     VARCHAR(500),
  ip_address  VARCHAR(45),
  status      ENUM('SUCCESS','FAILED') NOT NULL DEFAULT 'SUCCESS',
  INDEX idx_log_time (log_time),
  INDEX idx_log_branch (branch_id)
);

CREATE TRIGGER trg_audit_no_update BEFORE UPDATE ON audit_logs
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Audit logs cannot be edited';

CREATE TRIGGER trg_audit_no_delete BEFORE DELETE ON audit_logs
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Audit logs cannot be deleted';

-- ---------- 10. BACKUP RECORDS ----------
CREATE TABLE backups_log (
  backup_id    INT AUTO_INCREMENT PRIMARY KEY,
  backup_time  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  file_name    VARCHAR(200) NOT NULL,
  backup_type  ENUM('Manual','Automatic') NOT NULL,
  created_by   VARCHAR(50),
  size_kb      INT
);

-- ============================================================
-- LIMITED DATABASE USER FOR THE WEBSITE (security feature)
-- The website uses this user, NOT root.
-- It can only ADD and READ audit logs, never change or delete them.
-- ============================================================
DROP USER IF EXISTS 'complaint_app'@'localhost';
CREATE USER 'complaint_app'@'localhost' IDENTIFIED BY 'your-db-password-here';

GRANT SELECT, INSERT, UPDATE, DELETE ON campus_complaints.branches        TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_complaints.departments     TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_complaints.categories      TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_complaints.users           TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_complaints.complaints      TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_complaints.repair_costs    TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_complaints.spare_parts     TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_complaints.stock_transfers  TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT                 ON campus_complaints.audit_logs      TO 'complaint_app'@'localhost';
GRANT SELECT, INSERT                 ON campus_complaints.backups_log     TO 'complaint_app'@'localhost';
FLUSH PRIVILEGES;

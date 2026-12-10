CREATE DATABASE IF NOT EXISTS queue_db;
USE queue_db;

CREATE TABLE IF NOT EXISTS students (
  student_no VARCHAR(20) PRIMARY KEY,
  name VARCHAR(100) NOT NULL,
  course VARCHAR(50) NOT NULL DEFAULT 'BSCpE',
  tuition_balance DECIMAL(10,2) NOT NULL DEFAULT 10000.00
);

CREATE TABLE IF NOT EXISTS transactions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  ticket_id VARCHAR(12) UNIQUE NOT NULL,
  student_no VARCHAR(20) NOT NULL,
  name VARCHAR(100) NOT NULL,
  course VARCHAR(50),
  txn_type ENUM('Tuition','Miscellaneous','Others') NOT NULL,
  amount DECIMAL(10,2) NOT NULL DEFAULT 0,
  purpose VARCHAR(100) NULL,
  source ENUM('web','kiosk') NOT NULL,
  queue_no VARCHAR(10),
  status ENUM('pending','printing','waiting','serving','done','skipped') DEFAULT 'pending',
  paid TINYINT(1) DEFAULT 0,
  balance_after DECIMAL(10,2) NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  queued_at DATETIME,
  called_at DATETIME,
  done_at DATETIME
);

CREATE TABLE IF NOT EXISTS logs (
  id INT AUTO_INCREMENT PRIMARY KEY,
  ticket_id VARCHAR(12),
  action VARCHAR(100),
  ts DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE USER IF NOT EXISTS 'queue'@'localhost' IDENTIFIED BY 'queue123';
GRANT ALL PRIVILEGES ON queue_db.* TO 'queue'@'localhost';
FLUSH PRIVILEGES;

INSERT INTO students (student_no, name, course, tuition_balance) VALUES
  ('202214388', 'Jan Wayne Rey Godin',       'BSCpE', 10000.00),
  ('202216294', 'Charlies Reyes',            'BSCpE', 10000.00),
  ('202311445', 'Christian Gabriel Baluyot', 'BSCpE', 10000.00),
  ('201012641', 'Mart Joven Legaspi',        'BSCpE', 10000.00),
  ('202113263', 'Denzel Loyd Macasero',      'BSCpE', 10000.00),
  ('202216214', 'Mark Clarence Rodriguez',   'BSCpE', 10000.00)
ON DUPLICATE KEY UPDATE name = VALUES(name), course = VALUES(course);

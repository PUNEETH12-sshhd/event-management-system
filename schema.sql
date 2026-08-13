-- CampusConnect Database Schema
-- Run this in phpMyAdmin or MySQL CLI:  mysql -u root < schema.sql

CREATE DATABASE IF NOT EXISTS event_management
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE event_management;

-- ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    name       VARCHAR(120) NOT NULL,
    email      VARCHAR(180) NOT NULL UNIQUE,
    password   VARCHAR(255) NOT NULL,
    role       ENUM('organizer','attendee') DEFAULT 'attendee',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS events (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    title        VARCHAR(200) NOT NULL,
    description  TEXT,
    organizer_id INT NOT NULL,
    category     VARCHAR(60),
    event_date   DATE NOT NULL,
    location     VARCHAR(200),
    capacity     INT DEFAULT 100,
    poster       VARCHAR(255),
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (organizer_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS registrations (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    user_id         INT NOT NULL,
    event_id        INT NOT NULL,
    ticket_id       VARCHAR(50) NOT NULL UNIQUE,
    status          ENUM('Valid','Invalid','Used') DEFAULT 'Valid',
    registered_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id)  REFERENCES users(id)  ON DELETE CASCADE,
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ────────────────────────────────────────────────────────
-- scan_history.ticket_id  = registrations.id  (the PK, NOT ticket_id string)
CREATE TABLE IF NOT EXISTS scan_history (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    ticket_id   INT NOT NULL,          -- FK → registrations.id
    status      VARCHAR(30) DEFAULT 'Verified',
    scanned_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (ticket_id) REFERENCES registrations(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS feedbacks (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    event_id     INT NOT NULL,
    attendee_id  INT NOT NULL,
    rating       TINYINT NOT NULL CHECK (rating BETWEEN 1 AND 5),
    subject      VARCHAR(200),
    comment      TEXT,
    FOREIGN KEY (event_id)    REFERENCES events(id) ON DELETE CASCADE,
    FOREIGN KEY (attendee_id) REFERENCES users(id)  ON DELETE CASCADE
) ENGINE=InnoDB;

-- ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS messages (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    sender_id   INT NOT NULL,
    receiver_id INT NOT NULL,
    subject     VARCHAR(200),
    message     TEXT NOT NULL,
    sent_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (sender_id)   REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (receiver_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS notifications (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    organizer_id INT NOT NULL,
    message      TEXT NOT NULL,
    link         VARCHAR(255),
    is_read      TINYINT DEFAULT 0,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (organizer_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ────────────────────────────────────────────────────────
-- Sample organizer account  (password: admin123)
INSERT IGNORE INTO users (name, email, password, role) VALUES
('Admin Organizer', 'admin@campusconnect.com',
 '$2b$12$qmO8RFUM1nEZFfwYCM.SX.vz5JFvlhqaKMGqCL0s7kBIa5OlMuP7W',
 'organizer');

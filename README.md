# CampusConnect — Python/Flask Event Management System

A full Python/Flask conversion of the original PHP CampusConnect system.

---

## Features

- 🔐 Auth — Login, Register, Session management
- 🗓️ Events — Create, Browse, Delete events with poster upload
- ✅ Registration — Register for events with **email confirmation** (Gmail SMTP)
- 🎫 Tickets — QR code tickets (server-side generated PNG), download QR, PDF certificate
- 📷 Ticket Scanner — **Fixed** camera / upload / manual scan with proper backend validation
- 📊 Analytics — Charts, per-event breakdowns, rating averages
- 💬 Messages / Inbox — User-to-user messaging
- 🔔 Notifications — Organizer notifications for registrations & feedback
- ⭐ Feedback — Rate and review events
- 👥 User management — Organizer view of all users
- 🤖 Smart Chatbot — Rule-based assistant
- 🌙 Dark/Light theme toggle

---

## Setup

### 1. Install Python dependencies

```bash
pip install flask pymysql "qrcode[pil]" Pillow Werkzeug
```

### 2. Set up MySQL database

Import the schema (using XAMPP, phpMyAdmin, or CLI):

```bash
mysql -u root < schema.sql
```

This creates the `event_management` database with all required tables and a sample organizer account.

**Sample organizer login:**
- Email: `admin@campusconnect.com`
- Password: `admin123`

### 3. Configure database & email in `app.py`

Edit these sections near the top of `app.py`:

```python
# Database
DB_CONFIG = dict(
    host     = "localhost",
    user     = "root",
    password = "",          # your MySQL password
    db       = "event_management",
    ...
)

# Email (Gmail)
MAIL_USERNAME = "your.email@gmail.com"
MAIL_PASSWORD = "your_app_password"   # Gmail App Password (not your login password)
```

**To get a Gmail App Password:**
1. Enable 2-Factor Authentication on your Google account
2. Go to Google Account → Security → App Passwords
3. Create one for "Mail" → copy the 16-char password

### 4. Run the app

```bash
python app.py
```

Open your browser at: **http://localhost:5000**

---

## Database Schema Overview

| Table | Purpose |
|---|---|
| `users` | All users (organizers + attendees) |
| `events` | Events created by organizers |
| `registrations` | Attendee ↔ Event registrations with `ticket_id` |
| `scan_history` | Tracks which tickets have been scanned |
| `feedbacks` | Event ratings and comments |
| `messages` | User-to-user messages |
| `notifications` | Organizer notifications |

---

## Ticket Scanner Fix (Key Changes)

The original PHP scanner had these bugs — all fixed in Python:

1. **QR data mismatch** — QR encodes the plain `ticket_id` string; backend now matches directly against `registrations.ticket_id`
2. **scan_history FK** — correctly stores `registrations.id` (not `ticket_id` string) as the foreign key
3. **Duplicate scan detection** — checks `scan_history` before inserting; returns `Already Used` with previous scan time
4. **File upload scanning** — uses a separate hidden `<div id="fileReader">` element to avoid conflicts with the live camera element
5. **JSON parse errors** — raw server output shown in UI for easy debugging
6. **Camera restart** — camera auto-resumes after 3.5s so the next ticket can be scanned without page reload

---

## Project Structure

```
campusconnect_python/
├── app.py                  ← Main Flask application
├── schema.sql              ← MySQL database schema
├── requirements.txt        ← Python dependencies
├── README.md
├── static/
│   └── uploads/
│       └── posters/        ← Event poster images stored here
└── templates/
    ├── base.html           ← Layout + CSS
    ├── _topbar.html        ← Navigation macro
    ├── login.html
    ├── register.html
    ├── dashboard.html
    ├── events.html
    ├── my_events.html
    ├── create_event.html
    ├── tickets.html        ← QR codes generated server-side
    ├── scan_ticket.html    ← Fixed scanner
    ├── analytics.html
    ├── analytics_detail.html
    ├── give_feedback.html
    ├── messages.html
    ├── inbox.html
    ├── notifications.html
    ├── users.html
    ├── events_list.html
    ├── attendees_list.html
    ├── registrations_list.html
    └── feedback_list.html
```

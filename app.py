"""
CampusConnect — Python/Flask Event Management System
Full conversion from PHP. Includes:
  • Auth (login, register, sessions)
  • Events CRUD
  • Registration + email confirmation
  • QR Ticket generation
  • Ticket Scanner (camera / upload / manual) — FIXED
  • Analytics dashboard
  • Messaging / Inbox
  • Notifications
  • Feedback
  • User management

  *** Converted from PyMySQL → SQLite (built-in, no server needed) ***
"""

import os, secrets, io, base64, json, re, sqlite3
from datetime import datetime
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for,
                   session, jsonify, flash, send_file, abort)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

import qrcode
from PIL import Image

# ─────────────────────────────────────────────
#  App & Config
# ─────────────────────────────────────────────
app = Flask(__name__)
# SECRET_KEY must come from an environment variable and stay fixed across
# restarts/deploys, otherwise every deploy invalidates all existing sessions.
# Falls back to a random key only for local dev convenience.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

# ── SQLite database path ──────────────────────
DB_PATH = os.path.join(app.root_path, "event_management.db")

# ── Mail config (Gmail SMTP) ──────────────────
# Never hardcode real credentials here — set these in your host's
# environment variables (e.g. Render's "Environment" tab).
MAIL_SERVER   = "smtp.gmail.com"
MAIL_PORT     = 587
MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
MAIL_FROM     = os.environ.get("MAIL_FROM", f"CampusConnect <{MAIL_USERNAME}>")

# ── Upload folder ─────────────────────────────
UPLOAD_FOLDER  = os.path.join(app.root_path, "static", "uploads", "posters")
ALLOWED_IMAGES = {"png", "jpg", "jpeg", "gif", "webp"}
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ─────────────────────────────────────────────
#  DB helpers
# ─────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row   # rows behave like dicts
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn

def db_query(sql, params=(), one=False, commit=False):
    # SQLite uses ? placeholders; replace %s for safety
    sql = sql.replace("%s", "?")
    # Replace MySQL-specific functions
    sql = sql.replace("NOW()", "datetime('now')")
    sql = sql.replace("CURDATE()", "date('now')")
    conn = get_db()
    try:
        cur = conn.execute(sql, params)
        if commit:
            conn.commit()
            return cur.lastrowid
        rows = cur.fetchone() if one else cur.fetchall()
        # Convert sqlite3.Row to plain dict for easier use
        if one:
            return dict(rows) if rows else None
        return [dict(r) for r in rows] if rows else []
    finally:
        conn.close()

def db_execute(sql, params=()):
    return db_query(sql, params, commit=True)

# ─────────────────────────────────────────────
#  Database initialisation (creates tables)
# ─────────────────────────────────────────────
def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT    NOT NULL,
            email       TEXT    NOT NULL UNIQUE,
            password    TEXT    NOT NULL,
            role        TEXT    NOT NULL DEFAULT 'attendee',
            created_at  TEXT    DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS events (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            title        TEXT    NOT NULL,
            description  TEXT,
            organizer_id INTEGER NOT NULL,
            category     TEXT,
            event_date   TEXT,
            location     TEXT,
            capacity     INTEGER DEFAULT 0,
            poster       TEXT,
            created_at   TEXT    DEFAULT (datetime('now')),
            FOREIGN KEY (organizer_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS registrations (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id       INTEGER NOT NULL,
            event_id      INTEGER NOT NULL,
            ticket_id     TEXT    NOT NULL UNIQUE,
            status        TEXT    DEFAULT 'Valid',
            registered_at TEXT    DEFAULT (datetime('now')),
            FOREIGN KEY (user_id)  REFERENCES users(id),
            FOREIGN KEY (event_id) REFERENCES events(id)
        );

        CREATE TABLE IF NOT EXISTS feedbacks (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id    INTEGER NOT NULL,
            attendee_id INTEGER NOT NULL,
            rating      INTEGER,
            subject     TEXT,
            comment     TEXT,
            FOREIGN KEY (event_id)    REFERENCES events(id),
            FOREIGN KEY (attendee_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS notifications (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            organizer_id INTEGER NOT NULL,
            message      TEXT,
            link         TEXT,
            is_read      INTEGER DEFAULT 0,
            created_at   TEXT    DEFAULT (datetime('now')),
            FOREIGN KEY (organizer_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS messages (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id   INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            subject     TEXT,
            message     TEXT,
            sent_at     TEXT    DEFAULT (datetime('now')),
            FOREIGN KEY (sender_id)   REFERENCES users(id),
            FOREIGN KEY (receiver_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS scan_history (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id  INTEGER NOT NULL,
            status     TEXT    DEFAULT 'Verified',
            scanned_at TEXT    DEFAULT (datetime('now')),
            FOREIGN KEY (ticket_id) REFERENCES registrations(id)
        );
    """)
    conn.commit()
    conn.close()

# Initialise DB on startup
init_db()

# ─────────────────────────────────────────────
#  Auth decorators
# ─────────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper

def organizer_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        if session.get("role") != "organizer":
            flash("Organizer access required.", "error")
            return redirect(url_for("dashboard"))
        return f(*args, **kwargs)
    return wrapper

# ─────────────────────────────────────────────
#  Email helper
# ─────────────────────────────────────────────
def send_email(to_addr, to_name, subject, body):
    import smtplib, email.mime.text as _t, email.mime.multipart as _m
    try:
        msg = _m.MIMEMultipart()
        msg["From"]    = MAIL_FROM
        msg["To"]      = to_addr
        msg["Subject"] = subject
        msg.attach(_t.MIMEText(body, "plain"))
        with smtplib.SMTP(MAIL_SERVER, MAIL_PORT, timeout=10) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.login(MAIL_USERNAME, MAIL_PASSWORD)
            smtp.sendmail(MAIL_USERNAME, to_addr, msg.as_string())
        return True
    except Exception as e:
        app.logger.error(f"Email error to {to_addr}: {e}")
        return False

# ─────────────────────────────────────────────
#  QR Code helper
# ─────────────────────────────────────────────
def generate_qr_base64(data: str) -> str:
    img = qrcode.make(data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()

# ─────────────────────────────────────────────
#  Context processor
# ─────────────────────────────────────────────
@app.context_processor
def inject_globals():
    count = 0
    if session.get("role") == "organizer" and "user_id" in session:
        try:
            row = db_query(
                "SELECT COUNT(*) AS t FROM notifications "
                "WHERE organizer_id=? AND is_read=0",
                (session["user_id"],), one=True)
            count = row["t"] if row else 0
        except Exception:
            pass
    return dict(
        notif_count=count,
        session=session,
        now_date=datetime.today().strftime("%Y-%m-%d")
    )

# ─────────────────────────────────────────────
#  CHATBOT
# ─────────────────────────────────────────────
@app.route("/chatbot", methods=["POST"])
@login_required
def chatbot():
    data = request.get_json(force=True, silent=True) or {}
    msg  = (data.get("message") or "").lower().strip()
    responses = [
        (("create event","new event"), "To create an event go to '+ Create' in the nav bar (organizer only)."),
        (("ticket","my ticket"),       "View your tickets at My Tickets in the nav bar."),
        (("register",),                "Browse the Events page and click Register Now."),
        (("feedback",),                "Submit feedback via the Feedback link in your nav."),
        (("scan","scanner"),           "Use the Scanner page (organizer) to verify attendee tickets."),
        (("analytics",),               "Analytics are in the Analytics section of the nav."),
        (("message",),                 "Use the Messages page to contact other users."),
        (("notification",),            "Check the bell icon in the top bar for notifications."),
        (("help","what can"),          "I can help with: events, tickets, registration, feedback, scanner, analytics, messages."),
    ]
    for keywords, reply in responses:
        if any(k in msg for k in keywords):
            return jsonify(response=reply)
    return jsonify(response="I am not sure about that! Try asking about events, tickets, registration, or the scanner.")

# ═════════════════════════════════════════════
#  AUTH ROUTES
# ═════════════════════════════════════════════
@app.route("/", methods=["GET","POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    error = None
    if request.method == "POST":
        email    = request.form.get("email","").strip()
        password = request.form.get("password","")
        if not email or not password:
            error = "Both fields are required."
        else:
            user = db_query("SELECT * FROM users WHERE email=?", (email,), one=True)
            if not user:
                error = "No account found with that email."
            elif not check_password_hash(user["password"], password):
                error = "Incorrect password."
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["name"]    = user["name"]
                session["email"]   = user["email"]
                session["role"]    = user["role"].lower()
                return redirect(url_for("dashboard"))
    return render_template("login.html", error=error)

@app.route("/register", methods=["GET","POST"])
def register():
    error = success = None
    if request.method == "POST":
        name     = request.form.get("name","").strip()
        email    = request.form.get("email","").strip()
        password = request.form.get("password","")
        role     = request.form.get("role","attendee").lower()
        if not all([name, email, password, role]):
            error = "All fields are required."
        else:
            existing = db_query("SELECT id FROM users WHERE email=?", (email,), one=True)
            if existing:
                error = "Email already registered."
            else:
                hashed = generate_password_hash(password)
                db_execute("INSERT INTO users (name,email,password,role) VALUES (?,?,?,?)",
                           (name, email, hashed, role))
                success = "Account created! You can now log in."
    return render_template("register.html", error=error, success=success)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ═════════════════════════════════════════════
#  DASHBOARD
# ═════════════════════════════════════════════
@app.route("/dashboard")
@login_required
def dashboard():
    uid = session["user_id"]

    total_events        = (db_query("SELECT COUNT(*) AS t FROM events", one=True) or {}).get("t", 0)
    total_users         = (db_query("SELECT COUNT(*) AS t FROM users", one=True) or {}).get("t", 0)
    total_registrations = (db_query("SELECT COUNT(*) AS t FROM registrations", one=True) or {}).get("t", 0)
    total_feedbacks     = (db_query("SELECT COUNT(*) AS t FROM feedbacks", one=True) or {}).get("t", 0)

    events_raw = db_query("SELECT id, title FROM events ORDER BY event_date ASC")
    chart_data = []
    for ev in (events_raw or []):
        eid  = ev["id"]
        regs = (db_query("SELECT COUNT(*) AS t FROM registrations WHERE event_id=?",(eid,),one=True) or {}).get("t",0)
        avg  = (db_query("SELECT AVG(rating) AS a FROM feedbacks WHERE event_id=?",(eid,),one=True) or {}).get("a",0) or 0
        chart_data.append({"id":eid,"title":ev["title"],"registrations":regs,"avgRating":round(float(avg),1)})

    recent_feedback = db_query("""
        SELECT f.rating, f.subject, f.comment,
               e.title AS event_title, u.name AS user_name
        FROM feedbacks f
        LEFT JOIN events e ON f.event_id=e.id
        LEFT JOIN users  u ON f.attendee_id=u.id
        ORDER BY f.id DESC LIMIT 5
    """)

    upcoming = db_query("""
        SELECT e.id, e.title, e.event_date, e.location,
               (SELECT COUNT(*) FROM registrations r WHERE r.event_id=e.id) AS reg_count
        FROM events e
        WHERE e.event_date >= date('now')
        ORDER BY e.event_date ASC LIMIT 5
    """)

    return render_template("dashboard.html",
        total_events=total_events, total_users=total_users,
        total_registrations=total_registrations, total_feedbacks=total_feedbacks,
        chart_data=json.dumps(chart_data),
        recent_feedback=recent_feedback or [],
        upcoming=upcoming or [])

# ═════════════════════════════════════════════
#  EVENTS
# ═════════════════════════════════════════════
@app.route("/events")
@login_required
def events():
    uid = session["user_id"]
    rows = db_query("""
        SELECT e.*, u.name AS organizer_name,
               (SELECT COUNT(*) FROM registrations r  WHERE r.event_id=e.id) AS registered_count,
               (SELECT COUNT(*) FROM registrations r2 WHERE r2.event_id=e.id AND r2.user_id=?) AS is_registered
        FROM events e JOIN users u ON e.organizer_id=u.id
        ORDER BY e.event_date ASC
    """, (uid,))
    return render_template("events.html", events=rows or [], today=datetime.today().strftime("%Y-%m-%d"))

@app.route("/my-events")
@login_required
def my_events():
    uid = session["user_id"]
    rows = db_query("""
        SELECT r.ticket_id, r.status,
               e.id AS event_id, e.title, e.description,
               e.category, e.event_date, e.location, e.poster
        FROM registrations r JOIN events e ON r.event_id=e.id
        WHERE r.user_id=? ORDER BY e.event_date ASC
    """, (uid,))
    return render_template("my_events.html", regs=rows or [])

@app.route("/create-event", methods=["GET","POST"])
@organizer_required
def create_event():
    if request.method == "POST":
        title       = request.form.get("title","").strip()
        date        = request.form.get("date","")
        description = request.form.get("description","").strip()
        location    = request.form.get("location","").strip()
        category    = request.form.get("category","")
        capacity    = int(request.form.get("capacity",0) or 0)
        poster_path = None

        if not title or not date or not description or capacity < 1:
            return jsonify(success=False, message="Please fill all required fields.")

        file = request.files.get("poster")
        if file and file.filename:
            ext = file.filename.rsplit(".",1)[-1].lower()
            if ext in ALLOWED_IMAGES:
                fname = f"poster_{secrets.token_hex(8)}.{ext}"
                file.save(os.path.join(UPLOAD_FOLDER, fname))
                poster_path = f"uploads/posters/{fname}"

        db_execute("""
            INSERT INTO events (title,description,organizer_id,category,event_date,location,capacity,poster,created_at)
            VALUES (?,?,?,?,?,?,?,?,datetime('now'))
        """, (title, description, session["user_id"], category, date, location, capacity, poster_path))
        return jsonify(success=True, message="Event created successfully!")

    return render_template("create_event.html")

@app.route("/delete-event")
@login_required
def delete_event():
    eid = request.args.get("id", 0, type=int)
    db_execute("DELETE FROM events WHERE id=? AND organizer_id=?", (eid, session["user_id"]))
    return redirect(url_for("events"))

# ═════════════════════════════════════════════
#  REGISTER FOR EVENT  (+ email)
# ═════════════════════════════════════════════
@app.route("/register-event", methods=["POST"])
@login_required
def register_event():
    uid      = session["user_id"]
    uname    = session["name"]
    uemail   = session.get("email","")
    event_id = int(request.form.get("event_id", 0))

    dup = db_query("SELECT id FROM registrations WHERE user_id=? AND event_id=?",
                   (uid, event_id), one=True)
    if dup:
        return jsonify(success=False, message="Already registered for this event.")

    ticket_id = "TICKET-" + secrets.token_hex(4).upper()
    db_execute("INSERT INTO registrations (user_id,event_id,ticket_id,status) VALUES (?,?,?,'Valid')",
               (uid, event_id, ticket_id))

    ev = db_query("SELECT organizer_id,title,event_date,location FROM events WHERE id=?", (event_id,), one=True)
    if ev:
        msg = f"{uname} registered for your event: {ev['title']}"
        db_execute("INSERT INTO notifications (organizer_id,message,link,is_read,created_at) VALUES (?,?,?,0,datetime('now'))",
                   (ev["organizer_id"], msg, f"/analytics-detail/{event_id}"))
        body = f"""Hello {uname},

You are successfully registered for:

🎉 Event: {ev['title']}
📅 Date:  {ev['event_date']}
📍 Location: {ev['location']}
🎫 Ticket ID: {ticket_id}

Please keep this Ticket ID for event entry.

All the best 👍
CampusConnect — Digital Event Management System
"""
        try:
            send_email(uemail, uname, "Event Registration Confirmation", body)
        except Exception:
            pass

    return jsonify(success=True, message="Registration successful!", ticket_id=ticket_id)

# ═════════════════════════════════════════════
#  TICKETS
# ═════════════════════════════════════════════
@app.route("/tickets")
@login_required
def tickets():
    uid = session["user_id"]
    rows = db_query("""
        SELECT r.id AS reg_id,
               r.ticket_id AS ticket_code,
               r.status,
               e.id AS event_id, e.title, e.event_date,
               e.location, e.poster, e.description,
               (SELECT COUNT(*) FROM scan_history sh WHERE sh.ticket_id=r.id) AS is_scanned
        FROM registrations r JOIN events e ON r.event_id=e.id
        WHERE r.user_id=? ORDER BY e.event_date ASC
    """, (uid,))

    ticket_list = []
    for t in (rows or []):
        t = dict(t)
        t["qr_b64"] = generate_qr_base64(t["ticket_code"])
        ticket_list.append(t)

    return render_template("tickets.html", tickets=ticket_list,
                           today=datetime.today().strftime("%Y-%m-%d"))

# ═════════════════════════════════════════════
#  TICKET SCANNER
# ═════════════════════════════════════════════
@app.route("/scan-ticket")
@organizer_required
def scan_ticket():
    history = db_query("""
        SELECT sh.id, sh.ticket_id AS reg_id, sh.status, sh.scanned_at,
               r.ticket_id AS ticket_code,
               e.title AS event_title,
               u.name  AS attendee_name,
               u.email AS attendee_email
        FROM scan_history sh
        LEFT JOIN registrations r ON sh.ticket_id=r.id
        LEFT JOIN events e ON r.event_id=e.id
        LEFT JOIN users  u ON r.user_id=u.id
        ORDER BY sh.scanned_at DESC LIMIT 20
    """) or []
    total_verified = sum(1 for h in history if h["status"] == "Verified")
    return render_template("scan_ticket.html",
                           scan_history=history, total_verified=total_verified)

@app.route("/process-scan", methods=["POST"])
@login_required
def process_scan():
    data = request.get_json(force=True, silent=True) or {}
    raw_code = str(data.get("ticketId", "")).strip()

    if not raw_code:
        return jsonify(status="error", message="No ticket ID received")

    m = re.search(r"Ticket\s*ID\s*[:\-]\s*(.+)", raw_code, re.IGNORECASE)
    if m:
        raw_code = m.group(1).strip()

    if not raw_code:
        return jsonify(status="error", message="Empty ticket code")

    reg = db_query("""
        SELECT r.id AS reg_id, r.ticket_id AS ticket_code,
               u.name AS user_name, u.email AS user_email,
               e.title AS event_title, e.event_date
        FROM registrations r
        JOIN users  u ON r.user_id=u.id
        JOIN events e ON r.event_id=e.id
        WHERE r.ticket_id=? LIMIT 1
    """, (raw_code,), one=True)

    if not reg:
        return jsonify(status="error", message="Ticket not found in system")

    reg_id = reg["reg_id"]

    prev = db_query("SELECT id, scanned_at FROM scan_history WHERE ticket_id=? LIMIT 1",
                    (reg_id,), one=True)
    if prev:
        return jsonify(
            status="error",
            message="Already Used",
            ticketId   = reg["ticket_code"],
            eventTitle = reg["event_title"],
            userName   = reg["user_name"],
            userEmail  = reg["user_email"],
            scannedAt  = str(prev["scanned_at"])
        )

    try:
        db_execute("INSERT INTO scan_history (ticket_id,status,scanned_at) VALUES (?,'Verified',datetime('now'))",
                   (reg_id,))
    except Exception as e:
        return jsonify(status="error", message=f"DB insert error: {e}")

    return jsonify(
        status      = "success",
        message     = "Verified",
        ticketId    = reg["ticket_code"],
        eventTitle  = reg["event_title"],
        eventDate   = str(reg["event_date"]),
        userName    = reg["user_name"],
        userEmail   = reg["user_email"]
    )

# ═════════════════════════════════════════════
#  ANALYTICS
# ═════════════════════════════════════════════
@app.route("/analytics")
@login_required
def analytics():
    events_raw = db_query("SELECT id,title FROM events ORDER BY event_date ASC") or []
    total_users = (db_query("SELECT COUNT(*) AS t FROM users", one=True) or {}).get("t",0)
    chart_data = []
    for ev in events_raw:
        eid  = ev["id"]
        regs = (db_query("SELECT COUNT(*) AS t FROM registrations WHERE event_id=?",(eid,),one=True) or {}).get("t",0)
        avg  = (db_query("SELECT AVG(rating) AS a FROM feedbacks WHERE event_id=?",(eid,),one=True) or {}).get("a",0) or 0
        chart_data.append({"id":eid,"title":ev["title"],"registrations":regs,"avgRating":round(float(avg),1)})
    total_regs = sum(c["registrations"] for c in chart_data)
    rated = [c["avgRating"] for c in chart_data if c["avgRating"] > 0]
    avg_platform = round(sum(rated)/len(rated), 1) if rated else 0
    return render_template("analytics.html",
                           chart_data=json.dumps(chart_data),
                           chart_data_list=chart_data,
                           total_users=total_users,
                           events_count=len(events_raw),
                           total_regs=total_regs,
                           avg_platform_rating=avg_platform)

@app.route("/analytics-detail/<int:eid>")
@login_required
def analytics_detail(eid):
    ev = db_query("SELECT * FROM events WHERE id=?", (eid,), one=True)
    if not ev:
        abort(404)
    regs = db_query("""
        SELECT u.name, u.email, r.ticket_id, r.status, r.registered_at
        FROM registrations r JOIN users u ON r.user_id=u.id
        WHERE r.event_id=? ORDER BY r.registered_at DESC
    """, (eid,)) or []
    fbs = db_query("""
        SELECT f.rating,f.subject,f.comment, u.name AS user_name
        FROM feedbacks f JOIN users u ON f.attendee_id=u.id
        WHERE f.event_id=? ORDER BY f.id DESC
    """, (eid,)) or []
    avg_rating = (db_query("SELECT AVG(rating) AS a FROM feedbacks WHERE event_id=?",(eid,),one=True) or {}).get("a",0) or 0
    return render_template("analytics_detail.html", event=ev, registrations=regs,
                           feedbacks=fbs, avg_rating=round(float(avg_rating),1))

# ═════════════════════════════════════════════
#  FEEDBACK
# ═════════════════════════════════════════════
@app.route("/give-feedback", methods=["GET","POST"])
@login_required
def give_feedback():
    uid = session["user_id"]
    events_raw = db_query("""
        SELECT e.id, e.title, e.organizer_id
        FROM registrations r JOIN events e ON r.event_id=e.id
        WHERE r.user_id=? ORDER BY e.event_date DESC
    """, (uid,)) or []
    message = None
    if request.method == "POST":
        eid     = int(request.form.get("event_id",0))
        rating  = int(request.form.get("rating",0))
        subject = request.form.get("subject","").strip()
        comment = request.form.get("comment","").strip()
        if eid <= 0 or not (1 <= rating <= 5) or not subject:
            message = ("error", "Please fill all required fields.")
        else:
            existing = db_query("SELECT id FROM feedbacks WHERE attendee_id=? AND event_id=?",
                                (uid, eid), one=True)
            if existing:
                db_execute("UPDATE feedbacks SET rating=?,subject=?,comment=? "
                           "WHERE attendee_id=? AND event_id=?",
                           (rating, subject, comment, uid, eid))
                message = ("success","Feedback updated!")
            else:
                db_execute("INSERT INTO feedbacks (event_id,attendee_id,rating,subject,comment) "
                           "VALUES (?,?,?,?,?)", (eid, uid, rating, subject, comment))
                ev = db_query("SELECT organizer_id,title FROM events WHERE id=?",(eid,),one=True)
                if ev:
                    db_execute("INSERT INTO notifications (organizer_id,message,link,is_read,created_at) "
                               "VALUES (?,?,?,0,datetime('now'))",
                               (ev["organizer_id"], f"New feedback for: {ev['title']}",
                                f"/analytics-detail/{eid}"))
                message = ("success","Feedback submitted!")
    my_fbs = db_query("""
        SELECT f.*, e.title FROM feedbacks f JOIN events e ON f.event_id=e.id
        WHERE f.attendee_id=? ORDER BY f.id DESC
    """, (uid,)) or []
    return render_template("give_feedback.html", events=events_raw, message=message, my_feedbacks=my_fbs)

# ═════════════════════════════════════════════
#  MESSAGES / INBOX
# ═════════════════════════════════════════════
@app.route("/messages", methods=["GET","POST"])
@login_required
def messages():
    uid = session["user_id"]
    success_msg = error_msg = None
    if request.method == "POST":
        receiver_id = int(request.form.get("receiver_id",0))
        subject     = request.form.get("subject","").strip()
        msg_body    = request.form.get("message","").strip()
        if receiver_id > 0 and msg_body:
            db_execute("INSERT INTO messages (sender_id,receiver_id,subject,message,sent_at) "
                       "VALUES (?,?,?,?,datetime('now'))", (uid, receiver_id, subject, msg_body))
            success_msg = "Message sent!"
        else:
            error_msg = "Please select a user and write a message."
    users = db_query("SELECT id,name,role FROM users WHERE id!=?", (uid,)) or []
    inbox = db_query("""
        SELECT m.*, u.name AS sender_name
        FROM messages m JOIN users u ON m.sender_id=u.id
        WHERE m.receiver_id=? ORDER BY m.sent_at DESC
    """, (uid,)) or []
    return render_template("messages.html", users=users, inbox=inbox,
                           success_msg=success_msg, error_msg=error_msg)

@app.route("/inbox")
@login_required
def inbox():
    uid = session["user_id"]
    msgs = db_query("""
        SELECT m.*, u.name AS sender_name
        FROM messages m JOIN users u ON m.sender_id=u.id
        WHERE m.receiver_id=? ORDER BY m.sent_at DESC
    """, (uid,)) or []
    return render_template("inbox.html", messages=msgs)

# ═════════════════════════════════════════════
#  NOTIFICATIONS
# ═════════════════════════════════════════════
@app.route("/notifications")
@organizer_required
def notifications():
    uid = session["user_id"]
    db_execute("UPDATE notifications SET is_read=1 WHERE organizer_id=?", (uid,))
    notifs = db_query("SELECT * FROM notifications WHERE organizer_id=? ORDER BY id DESC", (uid,)) or []
    return render_template("notifications.html", notifs=notifs)

# ═════════════════════════════════════════════
#  USER MANAGEMENT
# ═════════════════════════════════════════════
@app.route("/users")
@organizer_required
def users_page():
    all_users = db_query("SELECT id,name,email,role,created_at FROM users ORDER BY id DESC") or []
    return render_template("users.html", users=all_users)

# ═════════════════════════════════════════════
#  ADMIN LISTS
# ═════════════════════════════════════════════
@app.route("/events-list")
@login_required
def events_list():
    evs = db_query("SELECT * FROM events ORDER BY event_date DESC") or []
    return render_template("events_list.html", events=evs)

@app.route("/attendees-list")
@login_required
def attendees_list():
    rows = db_query("SELECT id,name,email,role,created_at FROM users WHERE role='attendee' ORDER BY id DESC") or []
    return render_template("attendees_list.html", attendees=rows)

@app.route("/registrations-list")
@login_required
def registrations_list():
    rows = db_query("""
        SELECT r.ticket_id, r.status, r.registered_at,
               u.name AS user_name, u.email,
               e.title AS event_title
        FROM registrations r
        JOIN users  u ON r.user_id=u.id
        JOIN events e ON r.event_id=e.id
        ORDER BY r.id DESC
    """) or []
    return render_template("registrations_list.html", rows=rows)

@app.route("/feedback-list")
@login_required
def feedback_list():
    rows = db_query("""
        SELECT f.rating,f.subject,f.comment,
               u.name AS user_name, e.title AS event_title
        FROM feedbacks f
        JOIN users  u ON f.attendee_id=u.id
        JOIN events e ON f.event_id=e.id
        ORDER BY f.id DESC
    """) or []
    return render_template("feedback_list.html", rows=rows)

# ─────────────────────────────────────────────
if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "true").lower() == "true"
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=debug_mode, host="0.0.0.0", port=port)

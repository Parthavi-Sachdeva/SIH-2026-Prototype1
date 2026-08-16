"""Offline exam-integrity prototype: Flask, OpenCV, encrypted SQLite data.

Privacy invariant: frames are analysed in memory then discarded. The database
contains only event metadata; explanations are encrypted at rest.
"""
from __future__ import annotations

import os
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from threading import Lock, Thread

import cv2
from cryptography.fernet import Fernet
from flask import Flask, jsonify, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "events.db"
KEY_PATH = BASE_DIR / ".local-encryption.key"
RETENTION_DAYS = int(os.getenv("RETENTION_DAYS", "14"))
MAX_EVENTS = 250
CLIENT_EVENT_TYPES = {"gaze_off_screen", "second_face", "rapid_hand_movement", "posture_absent",
                      "face_absent", "possible_eye_occlusion", "possible_mouth_occlusion"}
app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SESSION_SECRET", secrets.token_urlsafe(32))
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("APP_ENV") == "production",
)
state_lock = Lock()
state = {"running": False, "camera": None, "last_error": None, "last_event_at": {}, "session_id": None}


def cipher() -> Fernet:
    """Create a device-local key once. Keep this file outside source control."""
    if not KEY_PATH.exists():
        KEY_PATH.write_bytes(Fernet.generate_key())
    return Fernet(KEY_PATH.read_bytes())


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def audit(action: str, target: str = "") -> None:
    with db() as connection:
        connection.execute("INSERT INTO audit_log(created_at,actor,action,target) VALUES(?,?,?,?)",
                           (now(), session.get("username", "system"), action, target))


def setup_database() -> None:
    with db() as connection:
        # One-time migration from the earlier plaintext prototype schema.
        existing = connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'").fetchone()
        if existing:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(events)")}
            if "details" in columns:
                legacy = connection.execute("SELECT id,created_at,event_type,confidence,details FROM events").fetchall()
                connection.execute("ALTER TABLE events RENAME TO events_plaintext_legacy")
                connection.execute("""CREATE TABLE events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
                    event_type TEXT NOT NULL, confidence REAL NOT NULL, details_encrypted TEXT NOT NULL)""")
                for row in legacy:
                    connection.execute("INSERT INTO events(id,created_at,event_type,confidence,details_encrypted) VALUES(?,?,?,?,?)",
                        (row["id"], row["created_at"], row["event_type"], row["confidence"], cipher().encrypt(row["details"].encode()).decode()))
                connection.execute("DROP TABLE events_plaintext_legacy")
        connection.execute("""CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
            event_type TEXT NOT NULL, confidence REAL NOT NULL, details_encrypted TEXT NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'pending', reviewed_by TEXT, reviewed_at TEXT)""")
        event_columns = {row["name"] for row in connection.execute("PRAGMA table_info(events)")}
        if "review_status" not in event_columns:
            connection.execute("ALTER TABLE events ADD COLUMN review_status TEXT NOT NULL DEFAULT 'pending'")
        if "reviewed_by" not in event_columns:
            connection.execute("ALTER TABLE events ADD COLUMN reviewed_by TEXT")
        if "reviewed_at" not in event_columns:
            connection.execute("ALTER TABLE events ADD COLUMN reviewed_at TEXT")
        if "session_id" not in event_columns:
            connection.execute("ALTER TABLE events ADD COLUMN session_id INTEGER")
        connection.execute("""CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, actor TEXT NOT NULL,
            action TEXT NOT NULL, target TEXT NOT NULL)""")
        connection.execute("""CREATE TABLE IF NOT EXISTS exam_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT)""")
        connection.execute("""CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, role TEXT NOT NULL)""")
        for username, password, role in (("admin", os.getenv("EXAM_ADMIN_PASSWORD", "change-me-admin"), "admin"),
                                         ("proctor", os.getenv("EXAM_PROCTOR_PASSWORD", "change-me-proctor"), "proctor")):
            if not connection.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                connection.execute("INSERT INTO users VALUES(?,?,?)", (username, generate_password_hash(password), role))
        cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()
        connection.execute("DELETE FROM events WHERE created_at < ?", (cutoff,))


def role_required(*roles: str):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") not in roles:
                return jsonify({"error": "Authentication with the required role is needed."}), 401
            return view(*args, **kwargs)
        return wrapped
    return decorator


def log_event(event_type: str, confidence: float, details: str) -> None:
    """Persist alert metadata, never video, audio, identity, or biometrics."""
    moment = time.monotonic()
    with state_lock:
        if moment - state["last_event_at"].get(event_type, 0) < 12:
            return
        state["last_event_at"][event_type] = moment
    with db() as connection:
        with state_lock:
            session_id = state["session_id"]
        connection.execute("INSERT INTO events(created_at,event_type,confidence,details_encrypted,session_id) VALUES(?,?,?,?,?)",
                           (now(), event_type, confidence, cipher().encrypt(details.encode()).decode(), session_id))
        connection.execute("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT ?)", (MAX_EVENTS,))
        cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()
        connection.execute("DELETE FROM events WHERE created_at < ?", (cutoff,))


def monitor_camera(camera_index: int) -> None:
    # Counts regions only—no recognition or face embedding is produced.
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    capture = cv2.VideoCapture(camera_index)
    if not capture.isOpened():
        with state_lock:
            state.update(running=False, last_error=f"Cannot open camera {camera_index}")
        return
    previous_gray = None
    face_missing_since = None
    try:
        while True:
            with state_lock:
                if not state["running"]:
                    break
            ok, frame = capture.read()
            if not ok:
                with state_lock:
                    state["last_error"] = "Camera frame could not be read."
                break
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            regions = detector.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=5, minSize=(50, 50))
            if len(regions) > 1:
                log_event("multiple_people", min(0.99, 0.65 + 0.1 * len(regions)),
                          f"{len(regions)} face-shaped regions in one view. Human review required.")
            if len(regions) == 0:
                face_missing_since = face_missing_since or time.monotonic()
                if time.monotonic() - face_missing_since > 3:
                    log_event("face_absent", 0.7,
                              "No face-shaped region was observed for over 3 seconds. This can result from framing or leaving the view.")
            else:
                face_missing_since = None
            if previous_gray is not None and cv2.absdiff(gray, previous_gray).mean() > 26:
                log_event("unusual_movement", 0.55, "High whole-frame movement; a proctor must check context.")
            previous_gray = gray
            time.sleep(0.08)
    finally:
        capture.release()
        with state_lock:
            state["running"] = False


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/login")
def login():
    data = request.get_json(silent=True) or {}
    with db() as connection:
        user = connection.execute("SELECT * FROM users WHERE username=?", (data.get("username", ""),)).fetchone()
    if not user or not check_password_hash(user["password_hash"], data.get("password", "")):
        return jsonify({"error": "Invalid username or password."}), 401
    session.update(username=user["username"], role=user["role"])
    audit("login")
    return jsonify({"username": user["username"], "role": user["role"]})


@app.post("/api/logout")
def logout():
    if session.get("username"):
        audit("logout")
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/session")
def current_session():
    with state_lock:
        active_id = state["session_id"]
    return jsonify({"username": session.get("username"), "role": session.get("role"), "active_session_id": active_id})


@app.get("/api/sessions")
@role_required("proctor", "admin")
def list_sessions():
    with db() as connection:
        rows = connection.execute("SELECT * FROM exam_sessions ORDER BY id DESC LIMIT 30").fetchall()
    with state_lock:
        active_id = state["session_id"]
    return jsonify({"active_session_id": active_id, "sessions": [dict(row) for row in rows]})


@app.post("/api/sessions")
@role_required("proctor", "admin")
def start_session():
    label = str((request.get_json(silent=True) or {}).get("label", "")).strip()
    if not label or len(label) > 80:
        return jsonify({"error": "Use an anonymous session label of up to 80 characters."}), 400
    with state_lock:
        if state["session_id"] is not None:
            return jsonify({"error": "End the active session before starting another."}), 409
    with db() as connection:
        session_id = connection.execute("INSERT INTO exam_sessions(label,started_at) VALUES(?,?)", (label, now())).lastrowid
    with state_lock:
        state["session_id"] = session_id
    audit("session_started", f"id={session_id}")
    return jsonify({"id": session_id, "label": label})


@app.post("/api/sessions/end")
@role_required("proctor", "admin")
def end_session():
    with state_lock:
        session_id = state["session_id"]
        if session_id is None:
            return jsonify({"error": "No active session."}), 409
        if state["running"]:
            return jsonify({"error": "Stop camera monitoring before ending the session."}), 409
        state["session_id"] = None
    with db() as connection:
        connection.execute("UPDATE exam_sessions SET ended_at=? WHERE id=?", (now(), session_id))
    audit("session_ended", f"id={session_id}")
    return jsonify({"ok": True})


@app.get("/api/sessions/stats")
@role_required("proctor", "admin")
def session_stats():
    with state_lock:
        session_id = state["session_id"]
    if session_id is None:
        return jsonify({"session_id": None, "total": 0, "by_type": []})
    with db() as connection:
        total = connection.execute("SELECT COUNT(*) FROM events WHERE session_id=?", (session_id,)).fetchone()[0]
        rows = connection.execute("SELECT event_type, COUNT(*) AS count FROM events WHERE session_id=? GROUP BY event_type ORDER BY count DESC", (session_id,)).fetchall()
    return jsonify({"session_id": session_id, "total": total, "by_type": [dict(row) for row in rows]})


@app.get("/api/status")
@role_required("proctor", "admin")
def status():
    with state_lock:
        return jsonify({"running": state["running"], "camera": state["camera"], "last_error": state["last_error"],
                        "privacy": "Frames are processed in memory and never saved or transmitted."})


@app.post("/api/monitor/start")
@role_required("proctor", "admin")
def start_monitor():
    camera = int((request.get_json(silent=True) or {}).get("camera", 0))
    with state_lock:
        if state["session_id"] is None:
            return jsonify({"error": "Start an anonymous exam session first."}), 409
        if state["running"]:
            return jsonify({"error": "Monitor is already running."}), 409
        state.update(running=True, camera=camera, last_error=None, last_event_at={})
    audit("monitor_started", str(camera))
    Thread(target=monitor_camera, args=(camera,), daemon=True).start()
    return jsonify({"ok": True})


@app.post("/api/monitor/stop")
@role_required("proctor", "admin")
def stop_monitor():
    with state_lock:
        state["running"] = False
    audit("monitor_stopped")
    return jsonify({"ok": True})


@app.get("/api/events")
@role_required("proctor", "admin")
def events():
    with state_lock:
        session_id = state["session_id"]
    with db() as connection:
        if session_id is None:
            rows = connection.execute("SELECT * FROM events ORDER BY id DESC LIMIT 100").fetchall()
        else:
            rows = connection.execute("SELECT * FROM events WHERE session_id=? ORDER BY id DESC LIMIT 100", (session_id,)).fetchall()
    decrypt = cipher()
    return jsonify([{**dict(row), "details": decrypt.decrypt(row["details_encrypted"].encode()).decode()} for row in rows])


@app.post("/api/events/client")
@role_required("proctor", "admin")
def client_event():
    """Accept a derived browser signal. This endpoint never accepts images or landmarks."""
    data = request.get_json(silent=True) or {}
    event_type = data.get("event_type")
    if event_type not in CLIENT_EVENT_TYPES:
        return jsonify({"error": "Unsupported browser event type."}), 400
    confidence = data.get("confidence")
    if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        return jsonify({"error": "Confidence must be a number from 0 to 1."}), 400
    with state_lock:
        if state["session_id"] is None:
            return jsonify({"error": "Start an anonymous exam session first."}), 409
    # Server-created text prevents client supplied identity, landmarks, or video metadata being stored.
    descriptions = {
        "gaze_off_screen": "Head-orientation proxy remained off-centre for the configured duration. Human review required.",
        "second_face": "More than one face was observed locally in the browser camera view. Human review required.",
        "rapid_hand_movement": "High hand-landmark movement was observed locally. This may be ordinary movement.",
        "posture_absent": "Pose landmarks were temporarily absent. This can result from framing or lighting.",
        "face_absent": "No face landmarks were observed for the configured duration. This can result from camera framing or a person leaving the view.",
        "possible_eye_occlusion": "Eye-region texture changed substantially from its local baseline. This may be glasses, lighting, movement, or an occlusion.",
        "possible_mouth_occlusion": "Mouth-region texture changed substantially from its local baseline. This may be a hand, mask, lighting, or movement.",
    }
    log_event(event_type, float(confidence), descriptions[event_type])
    audit("browser_signal_received", event_type)
    return jsonify({"ok": True})


@app.post("/api/events/<int:event_id>/review")
@role_required("proctor", "admin")
def review_event(event_id: int):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in {"pending", "dismissed", "escalated"}:
        return jsonify({"error": "Status must be pending, dismissed, or escalated."}), 400
    with db() as connection:
        updated = connection.execute("UPDATE events SET review_status=?, reviewed_by=?, reviewed_at=? WHERE id=?",
                                     (status, session["username"], now(), event_id)).rowcount
    if not updated:
        return jsonify({"error": "Alert not found."}), 404
    audit("event_reviewed", f"event={event_id}; status={status}")
    return jsonify({"ok": True})


@app.delete("/api/events")
@role_required("admin")
def clear_events():
    with db() as connection:
        connection.execute("DELETE FROM events")
    audit("events_deleted")
    return jsonify({"ok": True})


@app.get("/api/audit")
@role_required("admin")
def audit_log():
    with db() as connection:
        rows = connection.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 100").fetchall()
    return jsonify([dict(row) for row in rows])


setup_database()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)

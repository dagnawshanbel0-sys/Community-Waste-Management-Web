from flask import Flask, render_template, request, redirect, url_for, flash
import sqlite3
from pathlib import Path

app = Flask(__name__)
app.secret_key = "change-this-secret-key"
DB_PATH = Path(__file__).resolve().parent / "waste_management.db"

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with get_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS residents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            phone TEXT NOT NULL,
            area TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            phone TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            resident_id INTEGER NOT NULL,
            location TEXT NOT NULL,
            waste_type TEXT NOT NULL,
            description TEXT,
            status TEXT NOT NULL DEFAULT 'PENDING'
                CHECK(status IN ('PENDING','ASSIGNED','IN_PROGRESS','COMPLETED','CANCELLED')),
            worker_id INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(resident_id) REFERENCES residents(id),
            FOREIGN KEY(worker_id) REFERENCES workers(id)
        );
        """)

@app.route("/")
def dashboard():
    with get_db() as db:
        stats = {
            "residents": db.execute("SELECT COUNT(*) FROM residents").fetchone()[0],
            "workers": db.execute("SELECT COUNT(*) FROM workers").fetchone()[0],
            "requests": db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],
            "completed": db.execute("SELECT COUNT(*) FROM requests WHERE status='COMPLETED'").fetchone()[0],
            "pending": db.execute("SELECT COUNT(*) FROM requests WHERE status='PENDING'").fetchone()[0],
        }
        recent = db.execute("""
            SELECT r.id, p.full_name AS resident, r.location, r.waste_type,
                   r.status, COALESCE(w.full_name, 'Not assigned') AS worker
            FROM requests r
            JOIN residents p ON p.id=r.resident_id
            LEFT JOIN workers w ON w.id=r.worker_id
            ORDER BY r.id DESC LIMIT 6
        """).fetchall()
    return render_template("dashboard.html", stats=stats, recent=recent)

@app.route("/residents", methods=["GET", "POST"])
def residents():
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip()
        area = request.form.get("area", "").strip()
        if not all([name, phone, area]):
            flash("Please complete all resident fields.", "error")
        else:
            with get_db() as db:
                db.execute("INSERT INTO residents (full_name, phone, area) VALUES (?, ?, ?)",
                           (name, phone, area))
            flash("Resident registered successfully.", "success")
        return redirect(url_for("residents"))
    with get_db() as db:
        rows = db.execute("SELECT * FROM residents ORDER BY id DESC").fetchall()
    return render_template("residents.html", residents=rows)

@app.route("/workers", methods=["GET", "POST"])
def workers():
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip()
        if not name or not phone:
            flash("Please enter worker name and phone.", "error")
        else:
            try:
                with get_db() as db:
                    db.execute("INSERT INTO workers (full_name, phone) VALUES (?, ?)", (name, phone))
                flash("Worker registered successfully.", "success")
            except sqlite3.IntegrityError:
                flash("That worker phone number is already registered.", "error")
        return redirect(url_for("workers"))
    with get_db() as db:
        rows = db.execute("SELECT * FROM workers ORDER BY id DESC").fetchall()
    return render_template("workers.html", workers=rows)

@app.route("/requests", methods=["GET", "POST"])
def collection_requests():
    if request.method == "POST":
        resident_id = request.form.get("resident_id", type=int)
        location = request.form.get("location", "").strip()
        waste_type = request.form.get("waste_type", "").strip()
        description = request.form.get("description", "").strip()
        with get_db() as db:
            resident = db.execute("SELECT id FROM residents WHERE id=?", (resident_id,)).fetchone()
            if resident is None or not location or not waste_type:
                flash("Choose a resident and complete the required request fields.", "error")
            else:
                db.execute("""INSERT INTO requests
                    (resident_id, location, waste_type, description)
                    VALUES (?, ?, ?, ?)""",
                    (resident_id, location, waste_type, description))
                flash("Waste collection request created.", "success")
        return redirect(url_for("collection_requests"))

    search = request.args.get("q", "").strip()
    with get_db() as db:
        residents_list = db.execute("SELECT * FROM residents ORDER BY full_name").fetchall()
        workers_list = db.execute("SELECT * FROM workers ORDER BY full_name").fetchall()
        query = """
            SELECT r.*, p.full_name AS resident, p.area,
                   COALESCE(w.full_name, 'Not assigned') AS worker
            FROM requests r
            JOIN residents p ON p.id=r.resident_id
            LEFT JOIN workers w ON w.id=r.worker_id
        """
        if search:
            pattern = f"%{search}%"
            rows = db.execute(query + """
                WHERE CAST(r.id AS TEXT) LIKE ? OR p.full_name LIKE ?
                   OR p.area LIKE ? OR r.location LIKE ? OR r.status LIKE ?
                ORDER BY r.id DESC
            """, (pattern, pattern, pattern, pattern, pattern)).fetchall()
        else:
            rows = db.execute(query + " ORDER BY r.id DESC").fetchall()
    return render_template("requests.html", requests=rows, residents=residents_list,
                           workers=workers_list, search=search)

@app.route("/requests/<int:request_id>/assign", methods=["POST"])
def assign_request(request_id):
    worker_id = request.form.get("worker_id", type=int)
    with get_db() as db:
        worker = db.execute("SELECT id FROM workers WHERE id=?", (worker_id,)).fetchone()
        row = db.execute("SELECT status FROM requests WHERE id=?", (request_id,)).fetchone()
        if not row:
            flash("Request not found.", "error")
        elif not worker:
            flash("Please select a valid worker.", "error")
        elif row["status"] in ("COMPLETED", "CANCELLED"):
            flash("Completed or cancelled requests cannot be assigned.", "error")
        else:
            db.execute("UPDATE requests SET worker_id=?, status='ASSIGNED' WHERE id=?",
                       (worker_id, request_id))
            flash("Worker assigned successfully.", "success")
    return redirect(url_for("collection_requests"))

@app.route("/requests/<int:request_id>/status", methods=["POST"])
def update_status(request_id):
    status = request.form.get("status", "").upper()
    allowed = {"PENDING", "ASSIGNED", "IN_PROGRESS", "COMPLETED", "CANCELLED"}
    with get_db() as db:
        row = db.execute("SELECT worker_id FROM requests WHERE id=?", (request_id,)).fetchone()
        if status not in allowed:
            flash("Invalid request status.", "error")
        elif not row:
            flash("Request not found.", "error")
        elif status in {"ASSIGNED", "IN_PROGRESS"} and row["worker_id"] is None:
            flash("Assign a worker before selecting this status.", "error")
        else:
            db.execute("UPDATE requests SET status=? WHERE id=?", (status, request_id))
            flash("Request status updated.", "success")
    return redirect(url_for("collection_requests"))

@app.route("/reports")
def reports():
    with get_db() as db:
        counts = db.execute("""
            SELECT status, COUNT(*) AS total FROM requests GROUP BY status
        """).fetchall()
        totals = {row["status"]: row["total"] for row in counts}
        total_requests = sum(totals.values())
    return render_template("reports.html", totals=totals, total_requests=total_requests)

@app.route("/health")
def health():
    return {"status": "ok"}

if __name__ == "__main__":
    init_db()
    app.run(debug=True)

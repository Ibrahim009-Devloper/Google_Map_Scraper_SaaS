import os, sqlite3, hashlib, uuid, datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "users.db")

def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    c = _conn()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            approved INTEGER DEFAULT 0,
            daily_limit INTEGER DEFAULT 200,
            created_at TEXT
        )
    """)
    c.commit()
    c.close()

def _hash(pw):
    return hashlib.sha256(("salt_" + pw).encode()).hexdigest()

def create_user(name, email, password):
    email = email.strip().lower()
    init_db()
    c = _conn()
    try:
        c.execute("INSERT INTO users (name,email,password_hash,approved,daily_limit,created_at) VALUES (?,?,?,?,?,?)",
                  (name, email, _hash(password), 0, 200, datetime.datetime.now().isoformat()))
        c.commit()
        uid = c.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()["id"]
        return uid
    except sqlite3.IntegrityError:
        return None
    finally:
        c.close()

def get_user(email):
    init_db()
    c = _conn()
    row = c.execute("SELECT * FROM users WHERE email=?", (email.strip().lower(),)).fetchone()
    c.close()
    return dict(row) if row else None

def verify_user(email, password):
    u = get_user(email)
    if not u:
        return None
    if u["password_hash"] != _hash(password):
        return None
    return u

def list_users():
    init_db()
    c = _conn()
    rows = c.execute("SELECT id,name,email,approved,daily_limit,created_at FROM users ORDER BY id DESC").fetchall()
    c.close()
    return [dict(r) for r in rows]

def approve_user(email):
    init_db()
    c = _conn()
    c.execute("UPDATE users SET approved=1 WHERE email=?", (email.strip().lower(),))
    c.commit()
    c.close()

def set_limit(email, limit):
    init_db()
    c = _conn()
    c.execute("UPDATE users SET daily_limit=? WHERE email=?", (limit, email.strip().lower()))
    c.commit()
    c.close()

def is_approved(email):
    u = get_user(email)
    return bool(u and u.get("approved"))

def get_limit(email):
    u = get_user(email)
    if not u:
        return 200
    return u.get("daily_limit") or 200
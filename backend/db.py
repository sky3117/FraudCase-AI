import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from .config import DB_PATH

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases(
  id TEXT PRIMARY KEY, customer_name TEXT, customer_phone TEXT, customer_lang TEXT DEFAULT 'en',
  status TEXT DEFAULT 'received', created_at TEXT, updated_at TEXT, complaint_text TEXT,
  incident_date TEXT, source TEXT DEFAULT 'analyst', meta TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS evidence(
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, ref TEXT, kind TEXT, filename TEXT, path TEXT,
  extracted TEXT DEFAULT '{}', status TEXT DEFAULT 'uploaded', created_at TEXT);
CREATE TABLE IF NOT EXISTS transactions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, txn_id TEXT, ts TEXT, amount REAL, direction TEXT,
  payee_vpa TEXT, payee_name TEXT, channel TEXT, status TEXT, balance_after REAL, source_ref TEXT, raw TEXT);
CREATE TABLE IF NOT EXISTS analysis(
  case_id TEXT PRIMARY KEY, data TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS acks(
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, disc_id TEXT, note TEXT, analyst TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, ts TEXT, analyst TEXT, decision TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, ts TEXT, actor TEXT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS updates(
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, ts TEXT, lang TEXT, text TEXT, status TEXT, approved_by TEXT);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
"""

def now():
    return datetime.now().replace(microsecond=0).isoformat()

def _conn():
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c

@contextmanager
def tx():
    with _lock:
        c = _conn()
        try:
            yield c
            c.commit()
        finally:
            c.close()

def init():
    with tx() as c:
        c.executescript(SCHEMA)

def q(sql, args=()):
    with tx() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]

def one(sql, args=()):
    r = q(sql, args)
    return r[0] if r else None

def run(sql, args=()):
    with tx() as c:
        cur = c.execute(sql, args)
        return cur.lastrowid

def kv_get(key, default=None):
    r = one("SELECT value FROM kv WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default

def kv_set(key, value):
    run("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

def audit(case_id, actor, action, detail=""):
    run("INSERT INTO audit(case_id,ts,actor,action,detail) VALUES(?,?,?,?,?)", (case_id, now(), actor, action, detail))

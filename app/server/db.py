"""SQLite 持久化：访客会话、对话记录、线索、知识缺口。"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    channel TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    status TEXT DEFAULT '',
    sources TEXT DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
CREATE INDEX IF NOT EXISTS idx_messages_agent ON messages(agent_id, id);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL,
    session_id TEXT DEFAULT '',
    name TEXT DEFAULT '',
    contact TEXT NOT NULL,
    note TEXT DEFAULT '',
    status TEXT DEFAULT 'new',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gaps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL,
    session_id TEXT DEFAULT '',
    question TEXT NOT NULL,
    answer TEXT DEFAULT '',
    status TEXT DEFAULT 'open',
    created_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Database:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def _all(self, sql, params=()):
        with self.lock:
            cur = self.conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def _one(self, sql, params=()):
        rows = self._all(sql, params)
        return rows[0] if rows else None

    def _run(self, sql, params=()):
        with self.lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur.lastrowid

    # ---------- 会话 ----------
    def get_or_create_session(self, session_id: str | None, agent_id: str, channel: str = "visitor") -> dict:
        sid = (session_id or "").strip()
        if sid:
            row = self._one("SELECT * FROM sessions WHERE id = ?", (sid,))
            if row:
                return row
        sid = sid or uuid.uuid4().hex
        self._run("INSERT OR IGNORE INTO sessions(id, agent_id, created_at, channel) VALUES(?,?,?,?)",
                  (sid, agent_id, now(), channel))
        return self._one("SELECT * FROM sessions WHERE id = ?", (sid,))

    def add_message(self, session_id, agent_id, role, content, status="", sources=None) -> int:
        import json
        return self._run(
            "INSERT INTO messages(session_id, agent_id, role, content, status, sources, created_at) VALUES(?,?,?,?,?,?,?)",
            (session_id, agent_id, role, content, status, json.dumps(sources or [], ensure_ascii=False), now()),
        )

    def history(self, session_id, limit=12) -> list[dict]:
        rows = self._all(
            "SELECT role, content, status FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        )
        return list(reversed(rows))

    def count_messages(self, session_id, role=None) -> int:
        if role:
            row = self._one("SELECT COUNT(*) AS n FROM messages WHERE session_id = ? AND role = ?", (session_id, role))
        else:
            row = self._one("SELECT COUNT(*) AS n FROM messages WHERE session_id = ?", (session_id,))
        return int(row["n"]) if row else 0

    # ---------- 线索与缺口 ----------
    def add_lead(self, agent_id, session_id, name, contact, note) -> int:
        return self._run(
            "INSERT INTO leads(agent_id, session_id, name, contact, note, created_at) VALUES(?,?,?,?,?,?)",
            (agent_id, session_id or "", (name or "").strip()[:50], contact.strip()[:120], (note or "").strip()[:500], now()),
        )

    def add_gap(self, agent_id, session_id, question, answer) -> None:
        self._run(
            "INSERT INTO gaps(agent_id, session_id, question, answer, created_at) VALUES(?,?,?,?,?)",
            (agent_id, session_id or "", question.strip()[:500], (answer or "").strip()[:1000], now()),
        )

    def set_gap_status(self, gap_id: int, status: str) -> None:
        self._run("UPDATE gaps SET status = ? WHERE id = ?", (status, gap_id))

    def purge_agent(self, agent_id: str) -> None:
        with self.lock:
            for table in ("messages", "leads", "gaps", "sessions"):
                self.conn.execute(f"DELETE FROM {table} WHERE agent_id = ?", (agent_id,))
            self.conn.commit()

    def activity(self, agent_id, limit=50) -> dict:
        # 以「回答」为行：状态记在回答上，问题取同会话里它的上一条用户消息
        questions = self._all(
            "SELECT a.id, a.session_id, a.status, a.created_at,"
            " (SELECT u.content FROM messages u WHERE u.session_id = a.session_id AND u.role = 'user' AND u.id < a.id"
            "  ORDER BY u.id DESC LIMIT 1) AS content,"
            " COALESCE(s.channel, 'visitor') AS channel"
            " FROM messages a LEFT JOIN sessions s ON s.id = a.session_id"
            " WHERE a.agent_id = ? AND a.role = 'assistant' ORDER BY a.id DESC LIMIT ?", (agent_id, limit))
        gaps = self._all(
            "SELECT g.*, COALESCE(s.channel, 'visitor') AS channel FROM gaps g"
            " LEFT JOIN sessions s ON s.id = g.session_id"
            " WHERE g.agent_id = ? ORDER BY g.id DESC LIMIT ?", (agent_id, limit))
        leads = self._all("SELECT * FROM leads WHERE agent_id = ? ORDER BY id DESC LIMIT ?", (agent_id, limit))
        return {"questions": questions, "gaps": gaps, "leads": leads}

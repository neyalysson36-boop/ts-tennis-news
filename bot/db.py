import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY,
  url TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  summary TEXT,
  source TEXT NOT NULL,
  published REAL NOT NULL,
  found REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0,
  event_key TEXT, post_title TEXT, category TEXT, tournament TEXT,
  topic TEXT, brazil INTEGER DEFAULT 0, urgent INTEGER DEFAULT 0,
  sent_at REAL, message_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_status ON items(status);
CREATE TABLE IF NOT EXISTS sources(
  name TEXT PRIMARY KEY, last_ok REAL, last_error TEXT, fails INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT);
"""
# status: pending, sending, published, duplicate, irrelevant, rejected, expired, uncertain


class DB:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(path, timeout=30)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.executescript(SCHEMA)

    def q(self, sql, *args):
        with self.c:
            return self.c.execute(sql, args).fetchall()

    def add(self, item):
        with self.c:
            cur = self.c.execute(
                "INSERT OR IGNORE INTO items(url,title,summary,source,published,found)"
                " VALUES(?,?,?,?,?,?)",
                (item["url"], item["title"], item["summary"], item["source"],
                 item["published"], time.time()))
        return cur.rowcount == 1

    def update(self, item_id, **fields):
        cols = ",".join(f"{k}=?" for k in fields)  # nomes definidos só pelo código
        self.q(f"UPDATE items SET {cols} WHERE id=?", *fields.values(), item_id)

    def get(self, key, default=None):
        rows = self.q("SELECT value FROM state WHERE key=?", key)
        return rows[0]["value"] if rows else default

    def set(self, key, value):
        self.q("INSERT INTO state VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               key, str(value))

    def source_result(self, name, error=None):
        self.q("INSERT OR IGNORE INTO sources(name) VALUES(?)", name)
        if error:
            self.q("UPDATE sources SET last_error=?, fails=fails+1 WHERE name=?", error, name)
        else:
            self.q("UPDATE sources SET last_ok=?, fails=0 WHERE name=?", time.time(), name)
        return self.q("SELECT fails FROM sources WHERE name=?", name)[0]["fails"]

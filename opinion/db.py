"""social-bus: 多平台内容采集总线（第一步：接入与抽取，不做情绪分析）。

表结构固定，平台无关：
  posts   一条帖子/视频/微博（platform + pid 唯一）
  cursors 增量游标（每个平台每个 query 一条）
  runs    每次采集的成败记录（健康度看这里）
"""
import os
import sqlite3
import time
import json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")
DB_PATH = os.environ.get("BUS_DB", os.path.join(STATE, "social.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  platform   TEXT NOT NULL,
  pid        TEXT NOT NULL,
  sub        TEXT,              -- 子区/板块/频道名
  author     TEXT,
  title      TEXT,
  body       TEXT,
  url        TEXT,
  created_at TEXT,              -- ISO8601（平台时间）
  metrics    TEXT,              -- JSON: 点赞/播放/转发/评论…
  extra      TEXT,              -- JSON: 平台私有字段（bvid、aweme_id…）
  query      TEXT,              -- 由哪个查询抓到的
  fetched_at INTEGER,
  UNIQUE(platform, pid)
);
CREATE INDEX IF NOT EXISTS idx_posts_platform_time ON posts(platform, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_posts_query ON posts(query);

CREATE TABLE IF NOT EXISTS comments (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  platform   TEXT NOT NULL,
  post_pid   TEXT NOT NULL,     -- 所属帖子
  cid        TEXT NOT NULL,     -- 评论 id
  parent_cid TEXT,
  author     TEXT,
  body       TEXT,
  created_at TEXT,
  metrics    TEXT,              -- JSON: 点赞数等
  fetched_at INTEGER,
  UNIQUE(platform, post_pid, cid)
);
CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(platform, post_pid);

CREATE TABLE IF NOT EXISTS cursors (
  platform   TEXT NOT NULL,
  key        TEXT NOT NULL,
  value      TEXT,
  updated_at INTEGER,
  PRIMARY KEY(platform, key)
);

CREATE TABLE IF NOT EXISTS runs (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  platform   TEXT NOT NULL,
  action     TEXT,
  started_at INTEGER,
  ended_at   INTEGER,
  ok         INTEGER,
  n_new      INTEGER,
  n_seen     INTEGER,
  err        TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_platform ON runs(platform, started_at DESC);
"""


def ensure_schema(c=None):
    c = c or conn()
    c.executescript(SCHEMA)
    return c


def add_comments(rows, c=None):
    """rows: [{platform,post_pid,cid,parent_cid,author,body,created_at,metrics}] → 新增条数"""
    c = c or conn()
    n = 0
    now = int(time.time())
    for r in rows:
        if not (r.get("body") or "").strip():
            continue
        cur = c.execute(
            "INSERT OR IGNORE INTO comments(platform,post_pid,cid,parent_cid,author,body,created_at,metrics,fetched_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (r["platform"], str(r["post_pid"]), str(r["cid"]), r.get("parent_cid"), r.get("author"),
             r["body"][:4000], r.get("created_at"), json.dumps(r.get("metrics") or {}, ensure_ascii=False), now))
        n += cur.rowcount
    c.commit()
    return n


def conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=10000")
    return c


def init():
    with conn() as c:
        c.executescript(SCHEMA)


def upsert_posts(c, items, query=None):
    """返回 (新增数, 已存在数)。"""
    new = seen = 0
    now = int(time.time())
    for it in items:
        row = dict(platform=it["platform"], pid=str(it["pid"]), sub=it.get("sub"),
                   author=it.get("author"), title=(it.get("title") or "")[:500],
                   body=(it.get("body") or "")[:8000], url=it.get("url"),
                   created_at=it.get("created_at"),
                   metrics=json.dumps(it.get("metrics") or {}, ensure_ascii=False),
                   extra=json.dumps(it.get("extra") or {}, ensure_ascii=False),
                   query=query or it.get("query"), fetched_at=now)
        cur = c.execute(
            """INSERT INTO posts (platform,pid,sub,author,title,body,url,created_at,metrics,extra,query,fetched_at)
               VALUES (:platform,:pid,:sub,:author,:title,:body,:url,:created_at,:metrics,:extra,:query,:fetched_at)
               ON CONFLICT(platform,pid) DO UPDATE SET
                 body=excluded.body, metrics=excluded.metrics, fetched_at=excluded.fetched_at""",
            row)
        if cur.rowcount and c.total_changes:
            pass
        # ON CONFLICT 也会 count=1，用 existed 判断更稳
    c.commit()
    return new, seen


def insert_posts(c, items, query=None):
    """逐条 INSERT OR IGNORE，准确统计新增/重复。"""
    new = seen = 0
    now = int(time.time())
    for it in items:
        cur = c.execute(
            """INSERT OR IGNORE INTO posts (platform,pid,sub,author,title,body,url,created_at,metrics,extra,query,fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (it["platform"], str(it["pid"]), it.get("sub"), it.get("author"),
             (it.get("title") or "")[:500], (it.get("body") or "")[:8000], it.get("url"),
             it.get("created_at"), json.dumps(it.get("metrics") or {}, ensure_ascii=False),
             json.dumps(it.get("extra") or {}, ensure_ascii=False), query or it.get("query"), now))
        if cur.rowcount:
            new += 1
        else:
            seen += 1
    c.commit()
    return new, seen


def get_cursor(platform, key):
    with conn() as c:
        r = c.execute("SELECT value FROM cursors WHERE platform=? AND key=?", (platform, key)).fetchone()
        return r["value"] if r else None


def set_cursor(platform, key, value):
    with conn() as c:
        c.execute("""INSERT INTO cursors (platform,key,value,updated_at) VALUES (?,?,?,?)
                     ON CONFLICT(platform,key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
                  (platform, key, str(value), int(time.time())))
        c.commit()


def log_run(platform, action, started_at, ok, n_new, n_seen, err=None):
    with conn() as c:
        c.execute("""INSERT INTO runs (platform,action,started_at,ended_at,ok,n_new,n_seen,err)
                     VALUES (?,?,?,?,?,?,?,?)""",
                  (platform, action, started_at, int(time.time()), 1 if ok else 0, n_new, n_seen,
                   (err or "")[:500]))
        c.commit()


def stats():
    with conn() as c:
        rows = c.execute("""SELECT platform, COUNT(*) n, MAX(fetched_at) last, MIN(created_at) oldest, MAX(created_at) newest
                            FROM posts GROUP BY platform ORDER BY n DESC""").fetchall()
        return [dict(r) for r in rows]


def recent_runs(limit=40):
    with conn() as c:
        rows = c.execute("""SELECT * FROM runs ORDER BY id DESC LIMIT ?""", (limit,)).fetchall()
        return [dict(r) for r in rows]

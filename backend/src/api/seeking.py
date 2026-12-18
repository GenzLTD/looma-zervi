"""求职会话：打开匹配才生效，离开就停。

静默期即使 jobseeker_core 仍是 granted，匹配也不读简历。
推荐只用动作记录和 JD 需求，不写投递、不发面试。
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

_SHA_TZ = timezone(timedelta(hours=8))


def _now() -> str:
    return datetime.now(_SHA_TZ).strftime("%Y-%m-%dT%H:%M:%S%z")


def _cell(row, key: str, index: int) -> str:
    if row is None:
        return ""
    if isinstance(row, dict) or hasattr(row, "keys"):
        try:
            value = row[key]
        except Exception:
            value = None
        return "" if value is None else str(value)
    try:
        value = row[index]
    except Exception:
        return ""
    return "" if value is None else str(value)


def _ensure(conn) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS seeking_sessions (
            user_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            event_id TEXT
        )"""
    )
    columns = {row[1] for row in conn.execute("PRAGMA table_info(seeking_sessions)")}
    if "event_id" not in columns:
        conn.execute("ALTER TABLE seeking_sessions ADD COLUMN event_id TEXT")


def _ensure_event_window(conn) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(jobfair_events)")}
    if "starts_at" not in columns:
        conn.execute("ALTER TABLE jobfair_events ADD COLUMN starts_at TEXT")
    if "ends_at" not in columns:
        conn.execute("ALTER TABLE jobfair_events ADD COLUMN ends_at TEXT")


def _stamp(value: str, now: str) -> str:
    """日期按当天比较；带时间的值按完整时间比较。"""
    if len(value) == 10:
        return now[:10]
    return now


def window_is_open(status: str, starts_at: str, ends_at: str, now: str | None = None) -> bool:
    if status != "open":
        return False
    current = now or _now()
    if starts_at and _stamp(starts_at, current) < starts_at:
        return False
    if ends_at and _stamp(ends_at, current) > ends_at:
        return False
    return True


def is_active(db, user_id: str) -> bool:
    if not user_id or user_id == "guest-anon":
        return False
    with db.get_conn() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT status FROM seeking_sessions WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return _cell(row, "status", 0) == "active"


def current_session(db, user_id: str) -> dict:
    with db.get_conn() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT status, event_id FROM seeking_sessions WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    active = _cell(row, "status", 0) == "active"
    event_id = _cell(row, "event_id", 1).strip()
    return {"active": active, "event_id": event_id or None}


def start(db, user_id: str, event_id: str | None = None) -> None:
    now = _now()
    with db.get_conn() as conn:
        _ensure(conn)
        conn.execute(
            """INSERT INTO seeking_sessions
                   (user_id, status, started_at, ended_at, event_id)
               VALUES (?, 'active', ?, NULL, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                 status = 'active',
                 started_at = excluded.started_at,
                 ended_at = NULL,
                 event_id = excluded.event_id""",
            (user_id, now, event_id),
        )


def stop(db, user_id: str) -> None:
    now = _now()
    with db.get_conn() as conn:
        _ensure(conn)
        conn.execute(
            """INSERT INTO seeking_sessions
                   (user_id, status, started_at, ended_at, event_id)
               VALUES (?, 'ended', ?, ?, NULL)
               ON CONFLICT(user_id) DO UPDATE SET
                 status = 'ended', ended_at = excluded.ended_at, event_id = NULL""",
            (user_id, now, now),
        )


def _event_row(conn, event_id: str):
    _ensure_event_window(conn)
    return conn.execute(
        """SELECT id, name, status, starts_at, ends_at
           FROM jobfair_events WHERE id = ?""",
        (event_id,),
    ).fetchone()


def _member_role(conn, event_id: str, user_id: str) -> str:
    row = conn.execute(
        """SELECT role FROM jobfair_event_members
           WHERE event_id = ? AND user_id = ?""",
        (event_id, user_id),
    ).fetchone()
    return _cell(row, "role", 0)


def describe_event(db, event_id: str | None) -> dict | None:
    if not event_id:
        return None
    with db.get_conn() as conn:
        row = _event_row(conn, event_id)
    if row is None:
        return None
    return {
        "event_id": _cell(row, "id", 0),
        "name": _cell(row, "name", 1),
        "status": _cell(row, "status", 2),
        "starts_at": _cell(row, "starts_at", 3),
        "ends_at": _cell(row, "ends_at", 4),
    }


def check_event(db, user_id: str, event_id: str) -> dict | tuple:
    """本场求职者、场次开放、落在起止时间内才可进入。失败时返回 (payload, status)。"""
    with db.get_conn() as conn:
        row = _event_row(conn, event_id)
        role = _member_role(conn, event_id, user_id) if row is not None else ""
    if row is None:
        return {"error": "not_found", "message": "招聘会不存在"}, 404
    name = _cell(row, "name", 1)
    if not window_is_open(_cell(row, "status", 2), _cell(row, "starts_at", 3), _cell(row, "ends_at", 4)):
        return {
            "error": "event_closed",
            "message": "这场招聘会未开放，或还不在它的起止时间内。",
            "event_id": event_id,
        }, 403
    if role != "jobseeker":
        return {
            "error": "not_member",
            "message": "只有本场求职者可以在这场里打开匹配。",
            "event_id": event_id,
        }, 403
    return {
        "kind": "event",
        "event_id": event_id,
        "name": name,
        "starts_at": _cell(row, "starts_at", 3),
        "ends_at": _cell(row, "ends_at", 4),
    }


def list_windows(db, user_id: str) -> list[dict]:
    windows = [{"kind": "personal", "event_id": None, "name": "个人求职期"}]
    try:
        with db.get_conn() as conn:
            _ensure_event_window(conn)
            rows = conn.execute(
                """SELECT e.id, e.name, e.status, e.starts_at, e.ends_at
                   FROM jobfair_events e
                   JOIN jobfair_event_members m ON m.event_id = e.id
                   WHERE m.user_id = ? AND m.role = 'jobseeker'
                   ORDER BY e.created_at DESC""",
                (user_id,),
            ).fetchall()
    except Exception:
        return windows
    for row in rows:
        if not window_is_open(_cell(row, "status", 2), _cell(row, "starts_at", 3), _cell(row, "ends_at", 4)):
            continue
        windows.append({
            "kind": "event",
            "event_id": _cell(row, "id", 0),
            "name": _cell(row, "name", 1),
            "starts_at": _cell(row, "starts_at", 3),
            "ends_at": _cell(row, "ends_at", 4),
        })
    return windows


def require_window(db, user_id: str) -> dict | tuple:
    """会话必须还开着。若绑了场次，场次关闭或身份不再是求职者时拒绝，且不读简历。"""
    session = current_session(db, user_id)
    if not session["active"]:
        return {
            "error": "seeking_inactive",
            "message": "求职会话未开启。打开匹配后才会处理简历，静默期不会读取简历。",
        }, 403
    event_id = session["event_id"]
    if not event_id:
        return {"kind": "personal", "event_id": None, "name": "个人求职期", "companies": None}
    checked = check_event(db, user_id, event_id)
    if isinstance(checked, tuple):
        return checked
    with db.get_conn() as conn:
        rows = conn.execute(
            """SELECT c.name FROM jobfair_event_companies ec
               JOIN companies c ON c.id = ec.company_id
               WHERE ec.event_id = ?""",
            (event_id,),
        ).fetchall()
    checked["companies"] = {_cell(row, "name", 0).strip() for row in rows if _cell(row, "name", 0).strip()}
    return checked


def jobs_in_window(window: dict, jobs: list[dict]) -> list[dict]:
    companies = window.get("companies")
    if companies is None:
        return jobs
    return [job for job in jobs if str(job.get("company") or "").strip() in companies]


def signal_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    buf: list[str] = []

    def flush() -> None:
        if not buf:
            return
        word = "".join(buf).lower()
        buf.clear()
        if len(word) >= 2:
            tokens.add(word)
        cjk = "".join(ch for ch in word if "\u4e00" <= ch <= "\u9fff")
        for i in range(len(cjk) - 1):
            tokens.add(cjk[i : i + 2])

    for ch in text:
        if ch.isalnum() or "\u4e00" <= ch <= "\u9fff":
            buf.append(ch)
        else:
            flush()
    flush()
    return tokens


def rank_jobs(jobs: list[dict], signal: str, limit: int) -> list[dict]:
    """按动作记录和 JD 需求重合度排序。没有信号时返回空，不改用简历全文。"""
    tokens = signal_tokens(signal)
    if not tokens or limit <= 0:
        return []
    scored: list[dict] = []
    for job in jobs:
        title = str(job.get("title") or job.get("job_title") or "")
        company = str(job.get("company") or job.get("company_name") or job.get("companyName") or "")
        desc = str(job.get("description") or job.get("requirements") or "")
        score = (
            sum(3 for token in tokens if token in title.lower())
            + sum(2 for token in tokens if token in company.lower())
            + sum(1 for token in tokens if token in desc.lower())
        )
        if score <= 0:
            continue
        copy = dict(job)
        copy["signal_score"] = score
        scored.append(copy)
    scored.sort(key=lambda item: item["signal_score"], reverse=True)
    return scored[:limit]


def collect_signals(db, user_id: str) -> str:
    """动作记录标题/摘要，以及既往匹配报告里的岗位名、公司和 JD 片段。不读简历正文。"""
    parts: list[str] = []
    try:
        with db.get_conn() as conn:
            events = conn.execute(
                """SELECT title, summary FROM timeline_events
                   WHERE user_id = ? AND status = 'active'
                   ORDER BY occurred_at DESC LIMIT 40""",
                (user_id,),
            ).fetchall()
            for row in events:
                parts.append(_cell(row, "title", 0))
                parts.append(_cell(row, "summary", 1))
            items = conn.execute(
                """SELECT i.job_title, i.company_name, substr(i.jd_snapshot, 1, 240) AS jd
                   FROM match_report_items i
                   JOIN match_reports r ON r.id = i.report_id
                   WHERE r.user_id = ? AND r.status != 'deleted'
                   ORDER BY r.created_at DESC
                   LIMIT 40""",
                (user_id,),
            ).fetchall()
            for row in items:
                parts.append(_cell(row, "job_title", 0))
                parts.append(_cell(row, "company_name", 1))
                parts.append(_cell(row, "jd", 2))
    except Exception:
        return ""
    return "\n".join(part for part in parts if part.strip())

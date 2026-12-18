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
            ended_at TEXT
        )"""
    )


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


def start(db, user_id: str) -> None:
    now = _now()
    with db.get_conn() as conn:
        _ensure(conn)
        conn.execute(
            """INSERT INTO seeking_sessions (user_id, status, started_at, ended_at)
               VALUES (?, 'active', ?, NULL)
               ON CONFLICT(user_id) DO UPDATE SET
                 status = 'active', started_at = excluded.started_at, ended_at = NULL""",
            (user_id, now),
        )


def stop(db, user_id: str) -> None:
    now = _now()
    with db.get_conn() as conn:
        _ensure(conn)
        conn.execute(
            """INSERT INTO seeking_sessions (user_id, status, started_at, ended_at)
               VALUES (?, 'ended', ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                 status = 'ended', ended_at = excluded.ended_at""",
            (user_id, now, now),
        )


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

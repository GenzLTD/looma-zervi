# -*- coding: utf-8 -*-
"""灌 106 云端参会企业表（companies）：从 documents 岗位数据聚合生成。

背景：106 云端（api.szbolent.com）的 /v1/companies 路由挂 JOBFAIR_ENABLED 开关，
companies 表此前为 0 行；而 documents 已有 3416 条 doc_type='job' 岗位（约 900+ 家
企业）。本脚本在 106 宿主机上把岗位的企业名聚合灌入 companies 表，为下一次部署
打开 JOBFAIR_ENABLED 后的企业列表做数据准备。不删已有行、不覆盖 booth_no /
industry / attendance / created_at 等人工维护列（UPSERT 仅刷新 name/city/
job_count），可安全重复执行。

聚合规则：
    documents WHERE doc_type='job' AND status='processed'
    → 企业名 = parsed.company（strip，空跳过）
    → city   = 该企业岗位中出现最多的非空 parsed.location
    → job_count = 该企业 processed 岗位数
    → id     = "c-" + sha1(企业名) 前 16 位（确定性 ID，保证幂等）
    → booth_no / industry 无数据来源，新插入留空；attendance 默认 online_offline

用法（106 宿主机，系统 python3 即可，纯标准库，无需 venv）：
    python3 seed_companies_106.py --db /home/ubuntu/looma/data/looma.db --dry-run
    python3 seed_companies_106.py --db /home/ubuntu/looma/data/looma.db

写库前自动备份到同目录 backup-before-seed-companies-<ts>.db（--no-backup 跳过）。
SQLite WAL 模式支持在线读写，无需停 gunicorn；聚合读用 mode=ro，写入单事务短提交。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime

DEFAULT_DB = "/home/ubuntu/looma/data/looma.db"


def _company_id(name: str) -> str:
    return "c-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:16]


def _city_of(loc: str) -> str:
    """从地址里提取城市：剥掉省/自治区前缀后取到首个「市」；提取不出则原样返回。

    例：广东省清远市清城区银泉北路35号 → 清远市；中山市火炬开发区… → 中山市；
        福华路1号（无城市前缀）→ 原样保留兜底。
    """
    s = loc.strip()
    for sep in ("自治区", "省"):
        p = s.find(sep)
        if 0 <= p <= 6:
            s = s[p + len(sep):]
            break
    i = s.find("市")
    if 0 < i <= 8:
        return s[:i + 1]
    return loc.strip()


def aggregate(db_path: str) -> dict[str, dict]:
    """mode=ro 读岗位，聚合出 {企业名: {count, cities: Counter}}。"""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT metadata FROM documents WHERE doc_type='job' AND status='processed'"
        ).fetchall()
    finally:
        conn.close()

    stats: dict[str, dict] = {}
    bad_json = 0
    for (raw,) in rows:
        try:
            meta = json.loads(raw or "{}")
        except json.JSONDecodeError:
            bad_json += 1
            continue
        parsed = meta.get("parsed") or {}
        name = (parsed.get("company") or "").strip()
        if not name:
            continue
        entry = stats.setdefault(name, {"count": 0, "cities": Counter()})
        entry["count"] += 1
        loc = (parsed.get("location") or "").strip()
        if loc:
            entry["cities"][loc] += 1
    if bad_json:
        print(f"[warn] {bad_json} 行 metadata 非法 JSON，已跳过", file=sys.stderr)
    return stats


def backup(db_path: str) -> str:
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = db_path.rsplit("/", 1)[0] + f"/backup-before-seed-companies-{ts}.db"
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dst = sqlite3.connect(dest)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()
    return dest


def upsert(db_path: str, stats: dict[str, dict]) -> tuple[int, int]:
    """UPSERT companies；返回 (新插入数, 更新数)。单事务。"""
    conn = sqlite3.connect(db_path)
    try:
        existing = {row[0] for row in conn.execute("SELECT id FROM companies").fetchall()}
        inserted = updated = 0
        with conn:
            for name, entry in stats.items():
                raw_loc = entry["cities"].most_common(1)[0][0] if entry["cities"] else ""
                city = _city_of(raw_loc) if raw_loc else ""
                cid = _company_id(name)
                conn.execute(
                    """INSERT INTO companies (id, name, city, job_count, attendance)
                       VALUES (?, ?, ?, ?, 'online_offline')
                       ON CONFLICT(id) DO UPDATE SET
                         name = excluded.name,
                         city = excluded.city,
                         job_count = excluded.job_count""",
                    (cid, name, city, entry["count"]),
                )
                if cid in existing:
                    updated += 1
                else:
                    inserted += 1
    finally:
        conn.close()
    return inserted, updated


def main() -> int:
    ap = argparse.ArgumentParser(description="从 documents 岗位聚合灌 companies 表（106）")
    ap.add_argument("--db", default=DEFAULT_DB, help=f"looma.db 路径（默认 {DEFAULT_DB}）")
    ap.add_argument("--dry-run", action="store_true", help="只聚合统计，不写库不备份")
    ap.add_argument("--no-backup", action="store_true", help="跳过写库前备份（不建议）")
    args = ap.parse_args()

    stats = aggregate(args.db)
    top = sorted(stats.items(), key=lambda kv: -kv[1]["count"])[:5]
    print(f"聚合企业 {len(stats)} 家，岗位合计 {sum(e['count'] for e in stats.values())} 条")
    for name, entry in top:
        raw = entry["cities"].most_common(1)[0][0] if entry["cities"] else "-"
        print(f"  top: {name[:30]:<30} {entry['count']:>3} 岗  city={_city_of(raw) or '-'}")

    if args.dry_run:
        print("dry-run 结束，未写库")
        return 0

    if not args.no_backup:
        dest = backup(args.db)
        print(f"已备份: {dest}")

    inserted, updated = upsert(args.db, stats)
    total = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True).execute(
        "SELECT COUNT(*) FROM companies"
    ).fetchone()[0]
    print(f"完成: 新插入 {inserted}, 更新 {updated}, companies 现共 {total} 行")
    return 0


if __name__ == "__main__":
    sys.exit(main())

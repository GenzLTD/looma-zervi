#!/usr/bin/env python3
"""企业简称离线回填管道（owner 运营侧一次性/按场次执行，幂等可重跑）。

用途：给指定场次登记且有展位号的企业回填 companies.short_name /
short_name_source，供 GET /v1/jobfair/events/<id>/booths 只读展示。
/petview 热路径零外呼——QCC/DeepSeek 只在这里发生。

管道（与 2027-01-01 本地仿真结论一致）：
  1. QCC 核实主体（复用 jobfair_verify 批量骨架：缓存 + 6 家/次限额 +
     失败不打断）；未核实/非在营一律跳过，绝不给未核实主体起简称；
  2. 规则清洗优先（去括号/地名前缀/组织后缀，确定性、零成本）；
  3. 规则不出的才调 DeepSeek 措辞（temperature=0.1）；
  4. 结构化校验：简称 2-8 字符，且 "展位号 + 空格 + 简称" 总长 <= 20
     （result_show lines 上限）；不合法一律跳过该行，绝不截断全称凑数；
  5. 人工可覆盖：short_name_source='manual' 的行永不改写。

用法（在 backend 目录，.env 提供 QCC_AUTH_TOKEN / DEEPSEEK_API_KEY）：
  python scripts/backfill_company_short_names.py --event-id <uuid> [--dry-run]
      [--limit 50] [--db data/looma.db]

106 真机（SQLite）：cd ~/looma/current/backend && 同上。
退出码：0 成功（含跳过）；2 参数/数据错误；3 依赖配置缺失。
"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

MAX_LINE_LEN = 20   # result_show lines 每行 <=20 字符
SHORT_MIN, SHORT_MAX = 2, 8
DEFAULT_DEEPSEEK_BASE = "https://api.deepseek.com/v1"

# ── 1. 规则清洗 ─────────────────────────────────────────────────────────────
# 「中山市?」带 (?!大学) 负向前瞻：中山大学是主体名，不能当地名前缀剥掉
# （2027-01-01 真机教训：「中山大学附属第七医院」被剥成「大学附属第七医院」）。
_CITY_PREFIX = re.compile(
    r"^(广东省?|深圳市?|广州市?|湛江市?|佛山市?|珠海市?|东莞市?|中山市?(?!大学)|惠州市?|"
    r"江门市?|肇庆市?|汕头市?|潮州市?|揭阳市?|汕尾市?|北京市?|上海市?|杭州市?|"
    r"南京市?|武汉市?|成都市?|重庆市?|西安市?)+"
)
_SUFFIX = re.compile(r"(股份)?有限(责任)?公司$")


def rule_clean(name: str) -> str | None:
    s = re.sub(r"[（(].*?[)）]", "", name)      # 去括号备注（中英文括号）
    s = _CITY_PREFIX.sub("", s)                # 去地名前缀
    s = _SUFFIX.sub("", s)                     # 去组织后缀
    s = s.strip("·- ")
    return s if SHORT_MIN <= len(s) <= SHORT_MAX else None


# ── 2. DeepSeek 措辞（仅规则清洗失败时调用） ────────────────────────────────
_SYSTEM_PROMPT = (
    "你是企业简称提炼助手。给定企业全称，输出一个用于招聘会展位牌的简称。"
    "保留可识别核心名（品牌/机构名），去掉地名前缀与括号备注；"
    f"长度 {SHORT_MIN}-{SHORT_MAX} 个汉字（或等宽字符）；"
    "不得编造名称；只输出简称本身，不要解释、不要引号。"
)


def deepseek_short(name: str) -> str | None:
    api_key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    if not api_key:
        print("  [deepseek] DEEPSEEK_API_KEY 未配置，跳过 LLM 兜底", file=sys.stderr)
        return None
    base = (os.getenv("DEEPSEEK_BASE_URL") or DEFAULT_DEEPSEEK_BASE).rstrip("/")
    model = os.getenv("DEEPSEEK_MODEL") or "deepseek-chat"
    payload = __import__("json").dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": name},
        ],
        "temperature": 0.1,
        "max_tokens": 32,
    }).encode()
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = __import__("json").loads(resp.read())
        return (data["choices"][0]["message"]["content"] or "").strip()
    except Exception as e:  # 网络/限流/格式错——跳过，不打断整批
        print(f"  [deepseek] '{name[:16]}…' 调用失败: {e}", file=sys.stderr)
        return None


# ── 3. 主流程 ───────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description="企业简称离线回填管道")
    ap.add_argument("--event-id", required=True, help="招聘会场次 ID")
    ap.add_argument("--db", default=None, help="SQLite 路径（默认取 DATABASE_PATH 或 data/looma.db）")
    ap.add_argument("--limit", type=int, default=200, help="单次最多处理企业数")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不写库")
    args = ap.parse_args()

    # 只加载本仓库 .env（不覆盖已有环境变量），与后端运行时口径一致。
    try:
        from dotenv import load_dotenv
        load_dotenv(str(BACKEND_DIR / ".env"), override=False)
    except ImportError:
        pass

    db_path = args.db or os.getenv("DATABASE_PATH") or str(BACKEND_DIR / "data" / "looma.db")
    if not Path(db_path).exists():
        print(f"数据库不存在: {db_path}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cols = {r[1] for r in conn.execute("PRAGMA table_info(companies)")}
    if "companies" not in {
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='companies'"
        )
    }:
        print("companies 表不存在", file=sys.stderr)
        return 2
    # split 模式（默认）下 schema_loader 只做 CREATE IF NOT EXISTS，旧库不会
    # 自动补列——本脚本幂等自迁移，部署后直接跑即可。
    # dry-run 是只读预览：缺列时不执行 ALTER（2027-01-01 验收教训：ALTER 在
    # dry-run 判断之前跑，会给只读预览带来 schema 副作用），改按空简称降级预览。
    missing = [n for n in ("short_name", "short_name_source") if n not in cols]
    if args.dry_run:
        if missing:
            print(f"[dry-run] companies 缺列 {', '.join(missing)}"
                  "——真实执行时将自动补列；本次预览按空简称处理")
        select_short = (
            "'' AS short_name, '' AS short_name_source"
            if missing else "co.short_name, co.short_name_source"
        )
    else:
        for needed, ddl in (
            ("short_name", "ALTER TABLE companies ADD COLUMN short_name TEXT DEFAULT ''"),
            ("short_name_source",
             "ALTER TABLE companies ADD COLUMN short_name_source TEXT DEFAULT ''"),
        ):
            if needed not in cols:
                try:
                    conn.execute(ddl)
                    conn.commit()
                    print(f"[migrate] companies.{needed} 列已补")
                except sqlite3.OperationalError as e:
                    print(f"[migrate] 补列失败 {needed}: {e}", file=sys.stderr)
                    return 2
        select_short = "co.short_name, co.short_name_source"

    ev = conn.execute(
        "SELECT id, name, status FROM jobfair_events WHERE id = ?",
        (args.event_id,),
    ).fetchone()
    if not ev:
        print(f"场次不存在: {args.event_id}", file=sys.stderr)
        return 2
    print(f"场次: {ev['name']} ({ev['status']})  db={db_path}")

    rows = conn.execute(
        f"""SELECT co.id, co.name, co.booth_no, {select_short}
             FROM jobfair_event_companies ec
             JOIN companies co ON co.id = ec.company_id
            WHERE ec.event_id = ? AND co.booth_no <> ''
            ORDER BY co.booth_no, co.name
            LIMIT ?""",
        (args.event_id, args.limit),
    ).fetchall()
    todo = [
        r for r in rows
        if not (r["short_name"] or "").strip()
        or (r["short_name_source"] or "").strip() == ""
    ]
    # manual 覆盖保护：已有简称且 source=manual 的行永不改写
    todo = [r for r in todo if (r["short_name_source"] or "") != "manual"]
    done = [r for r in rows if r not in todo]
    print(f"登记且有展位号 {len(rows)} 家；待回填 {len(todo)} 家；已完成/人工 {len(done)} 家")
    if not todo:
        return 0

    # QCC 批量核实（复用 jobfair_verify：缓存 + 6 家/次 + 失败不打断）
    from src.credit.jobfair_verify import verify_companies_for_jobfair
    vr = verify_companies_for_jobfair([r["name"] for r in todo], allow_network=True)

    updated = 0
    for r in todo:
        name, booth = r["name"], r["booth_no"]
        v = vr.get(name, {})
        if not v.get("verified"):
            print(f"  SKIP 主体未核实({v.get('source', '?')}): {booth} {name[:24]}")
            continue
        short, source = rule_clean(name), "rule"
        if short is None:
            cand = deepseek_short(name)
            short, source = (cand, "deepseek") if cand else (None, "")
        if short is None or len(f"{booth} {short}") > MAX_LINE_LEN:
            print(f"  SKIP 简称无效/超{MAX_LINE_LEN}字符: {booth} {name[:24]}")
            continue
        line = f"{booth} {short}"
        print(f"  OK    {line:<24} [{source}]  ({name[:20]}…)" if len(name) > 20
              else f"  OK    {line:<24} [{source}]  ({name})")
        if not args.dry_run:
            conn.execute(
                "UPDATE companies SET short_name = ?, short_name_source = ? WHERE id = ?",
                (short, source, r["id"]),
            )
        updated += 1

    if not args.dry_run:
        conn.commit()
    conn.close()
    print(f"完成：回填 {updated}/{len(todo)} 家" + ("（dry-run，未写库）" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())

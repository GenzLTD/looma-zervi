# -*- coding: utf-8 -*-
"""刀3 验证门禁：
① core_schema 空库独立建库；② core+product 同库依次建库；
③ FK 方向门禁：product 表 FK 目标 ∈ {users} ∪ product；core 表 FK 目标 ∈ core；
④ PRAGMA foreign_key_check 零违规；⑤ 实库（looma.db）FK 方向同扫描（防 DDL 与运行库漂移）。
退出码 0 = 全绿。"""
import sqlite3, os, sys, io

ROOT = str(__import__("pathlib").Path(__file__).resolve().parents[1])
CORE_SQL = os.path.join(ROOT, "src", "db", "core_schema.sql")
PROD_SQL = os.path.join(ROOT, "src", "db", "product_schema.sql")
LIVE_DB = os.path.join(ROOT, "data", "looma.db")
# 锚表仍是原来 7 张。35f0465 在同一份 core_schema 里追加邀请和设备凭证。
CORE = {"users", "user_identities", "consents", "audit_logs",
        "signal_ingest", "signal_outbox", "signal_dlq",
        "invitations", "invitation_redemptions", "tenant_audience_policies",
        "device_challenges", "device_credentials", "device_counter", "pop_replay"}
# product 侧表集显式声明，避免又一次「期望值过期」把合法 DDL 误判为失败。
# 历史：b3c5374 时 core14 + product50 = 64；此后合法新增
# 6520ff2 jobfair 8 张 + b04f51c 场景 3 张 + def1ad5 derived_profiles 1 张
# c7c9833 US1 注销审计 account_deletions + US3 远程开关 app_config 共 2 张
# 2026-12-21 管理台工单 support_tickets + support_ticket_messages 共 2 张
# jobfair_checkins：现场签到记账，不授予场次成员。
# 2026-12-25 诗词主题征集 poetry_theme_suggestions 1 张。
# → 当前 core14 + product68 = 82 张。缺表/多表都会在此门禁暴露。
PRODUCT = {
    "account_deletions", "app_config",
    "act1_sessions", "applications", "appointment_records", "appointment_sessions",
    "articles", "boost_consumptions", "boost_packs", "candidates",
    "challenge_entries", "challenge_rounds", "chunks", "columns", "companies",
    "derived_profiles", "documents", "domain_visits", "driver_profiles",
    "emergent_strategy_log", "enterprise_users", "enterprises", "favorites",
    "feedback", "fleet_members", "fleets", "game_profiles", "huawei_push_tokens",
    "invite_codes", "invite_redemptions", "job_posts", "jobfair_checkins",
    "jobfair_event_companies",
    "jobfair_event_members", "jobfair_events", "llm_usage", "match_consensus",
    "match_report_items", "match_reports", "micro_feedback", "mission_completions",
    "narrative_events", "narrative_feedback", "narrative_sessions",
    "navigator_memories", "online_resumes", "orders", "poems",
    "poetry_theme_suggestions", "product_events",
    "query_logs", "quiz_sessions", "quota_records", "report_sharing",
    "sales_inquiries", "service_records", "share_codes", "sms_code_sessions",
    "spread_bonus_grants", "subscriptions", "support_ticket_messages", "support_tickets",
    "timeline_events", "trust_attestations", "trust_memories", "usage_logs",
    "value_imprints", "verification_audit_log",
}
EXPECT_TABLES = len(CORE) + len(PRODUCT)

fails = []

def check(label, ok, detail=""):
    print("%-38s %-4s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        fails.append(label)

def load(path):
    with io.open(path, "r", encoding="utf-8") as f:
        return f.read()

# ① core 独立建库
db1 = sqlite3.connect(":memory:")
db1.execute("PRAGMA foreign_keys=ON")
try:
    db1.executescript(load(CORE_SQL))
    n = db1.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
    check("① core_schema 空库独立建库", n == len(CORE), "tables=%d 期望=%d" % (n, len(CORE)))
except Exception as e:
    check("① core_schema 空库独立建库", False, str(e)[:120])

# ② core+product 同库依次建库
db2 = sqlite3.connect(":memory:")
db2.execute("PRAGMA foreign_keys=ON")
try:
    db2.executescript(load(CORE_SQL) + load(PROD_SQL))
    actual = {r[0] for r in db2.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    t, v = len(actual), db2.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0]
    missing = sorted(PRODUCT - actual)
    extra = sorted(actual - PRODUCT - CORE)
    ok = t == EXPECT_TABLES and v == 3 and not missing and not extra
    check("② 同库依次建库", ok,
          "tables=%d(期望%d) views=%d(期望3) missing=%s extra=%s" %
          (t, EXPECT_TABLES, v, missing[:5], extra[:5]))
except Exception as e:
    check("② 同库依次建库", False, str(e)[:120])

# ③/④ FK 方向门禁 + foreign_key_check（在 ② 的同库上）
def fk_map(conn):
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    m = {}
    for t in tables:
        m[t] = [(r[2] if r[2] else "rowid") for r in conn.execute(
            "PRAGMA foreign_key_list(%s)" % t)]
    return m

m = fk_map(db2)
prod_bad = [(t, tgt) for t, tgts in m.items() if t not in CORE
            for tgt in tgts if tgt in CORE and tgt != "users"]
check("③a product FK 只许→users(id)", not prod_bad, str(prod_bad[:5]))
core_bad = [(t, tgt) for t, tgts in m.items() if t in CORE
            for tgt in tgts if tgt not in CORE]
check("③b core FK 不指向 product", not core_bad, str(core_bad[:5]))
viol = db2.execute("PRAGMA foreign_key_check").fetchall()
check("④ foreign_key_check 零违规", not viol, "%d rows" % len(viol))

# ⑤ 实库同扫描（防漂移）。CI 检出没有 looma.db 时跳过，不把缺文件当成结构失败。
if not os.path.exists(LIVE_DB):
    check("⑤ 实库 FK 方向同门禁", True, "无实库，跳过")
else:
    try:
        live = sqlite3.connect(LIVE_DB)
        live.execute("PRAGMA query_only=ON")
        ml = fk_map(live)
        lb = [(t, tgt) for t, tgts in ml.items() if t not in CORE
              for tgt in tgts if tgt in CORE and tgt != "users"]
        cb = [(t, tgt) for t, tgts in ml.items() if t in CORE
              for tgt in tgts if tgt not in CORE]
        check("⑤ 实库 FK 方向同门禁", not lb and not cb, "prod:%s core:%s" % (lb[:3], cb[:3]))
    except Exception as e:
        check("⑤ 实库 FK 方向同门禁", False, str(e)[:120])

print()
if fails:
    print("verdict: FAIL:%s" % ",".join(fails)); sys.exit(1)
print("verdict: PASS（两份 DDL 可独立建库 + FK 方向门禁绿）")

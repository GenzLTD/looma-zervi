"""
ai-passport NTAG 入口落地页（106 母舰接入提案 §5.1 / Phase 1）。

NTAG 里只写 `<entry_url>?short_id=<short_id>`，其中 entry_url 形如
`/j/<event_id>`。本页由 looma 直接提供（也可由 nginx 反代到此路由）：

  * 纯 GET、纯 SELECT —— **打开页面绝不隐式创建签到行**；
  * 只从 query 读 `short_id`，token / resume / profile 等参数一律忽略；
  * 显示场次上下文 + 一个**显式按钮**，点击后才由浏览器调用
    `POST /v1/jobfair/check-in/visitor`；
  * 场次不存在 / 已结束 / 短 ID 非法都给出明确页面，不静默跳转、不编数据。
"""
from __future__ import annotations

import logging

from flask import Blueprint, current_app, render_template_string, request

from src.api.routes.jobfair_event_routes import _SHORT_ID_RE

logger = logging.getLogger("looma.jobfair_landing")
jobfair_landing_bp = Blueprint("jobfair_landing", __name__)

_LANDING_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>招聘会入场 · AI Passport</title>
<style>
  body { font-family: -apple-system, "PingFang SC", sans-serif; margin: 0;
         background: #0f1115; color: #f2f3f5; padding: 24px; }
  .card { max-width: 460px; margin: 8vh auto; background: #1b1f27;
          border-radius: 16px; padding: 28px; box-shadow: 0 8px 32px #0006; }
  h1 { font-size: 20px; margin: 0 0 6px; }
  .sub { color: #9aa3b2; font-size: 13px; margin-bottom: 22px; }
  .row { display: flex; justify-content: space-between; font-size: 14px;
         padding: 9px 0; border-bottom: 1px solid #2b303b; }
  .row span:first-child { color: #9aa3b2; }
  button { width: 100%; margin-top: 24px; padding: 14px; font-size: 16px;
           border: 0; border-radius: 10px; background: #3b82f6; color: #fff;
           cursor: pointer; }
  button[disabled] { background: #3a4050; color: #8a93a3; cursor: default; }
  #result { margin-top: 16px; font-size: 14px; min-height: 20px; }
  .err { color: #f87171; }
  .ok { color: #4ade80; }
</style>
</head>
<body>
<div class="card">
  <h1>{{ title|e }}</h1>
  <div class="sub">AI Passport · 入场确认</div>
  {% if can_checkin %}
  <div class="row"><span>场次</span><span>{{ event_name|e }}</span></div>
  <div class="row"><span>状态</span><span>{{ event_status|e }}</span></div>
  <div class="row"><span>时间</span><span>{{ event_time|e }}</span></div>
  <div class="row"><span>入场卡</span><span>{{ short_id|e }}</span></div>
  <button id="checkin" type="button">确认入场签到</button>
  {% else %}
  <div class="row"><span>说明</span><span>{{ message|e }}</span></div>
  <button type="button" disabled>无法签到</button>
  {% endif %}
  <div id="result" class="{{ 'err' if not can_checkin else '' }}">{{ message|e if not can_checkin else '' }}</div>
</div>
{% if can_checkin %}
<script>
document.getElementById('checkin').addEventListener('click', async function () {
  const btn = this;
  btn.disabled = true;
  const out = document.getElementById('result');
  try {
    const resp = await fetch('/v1/jobfair/check-in/visitor', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ event_id: {{ event_id|tojson }}, short_id: {{ short_id|tojson }} })
    });
    const data = await resp.json();
    if (resp.ok && data.checked_in) {
      out.className = 'ok';
      out.textContent = '签到成功，欢迎入场';
    } else {
      out.className = 'err';
      out.textContent = (data && data.message) ? data.message : '签到失败';
      btn.disabled = false;
    }
  } catch (e) {
    out.className = 'err';
    out.textContent = '网络异常，请重试';
    btn.disabled = false;
  }
});
</script>
{% endif %}
</body>
</html>
"""


def _db():
    from src.db.manager import DatabaseManager

    return DatabaseManager(current_app.config.get("DATABASE_PATH", "data/looma.db"))


def _render(title: str, message: str, *, can_checkin: bool = False, **ctx):
    return render_template_string(
        _LANDING_HTML,
        title=title,
        message=message,
        can_checkin=can_checkin,
        event_name=ctx.get("event_name", ""),
        event_status=ctx.get("event_status", ""),
        event_time=ctx.get("event_time", ""),
        short_id=ctx.get("short_id", ""),
        event_id=ctx.get("event_id", ""),
    )


@jobfair_landing_bp.route("/j/<event_id>", methods=["GET"])
def jobfair_landing(event_id: str):
    """NTAG 入口页。只读展示，签到必须经页面上的显式按钮触发。"""
    short_id = str(request.args.get("short_id") or "").strip()
    if not short_id or not _SHORT_ID_RE.fullmatch(short_id):
        return _render("无法入场", "入场卡短 ID 缺失或格式不合法")
    if not event_id.strip():
        return _render("无法入场", "缺少场次标识")

    try:
        with _db().get_conn() as conn:
            event = conn.execute(
                "SELECT id, name, status, starts_at, ends_at FROM jobfair_events WHERE id = ?",
                (event_id,),
            ).fetchone()
    except Exception as e:
        logger.error("jobfair landing lookup failed: %s", e)
        return _render("暂时无法入场", "服务暂时不可用，请稍后重试")

    if not event:
        return _render("无法入场", "招聘会不存在或场次标识有误")
    ev = dict(event)
    if ev["status"] == "closed":
        return _render("本场已结束", "该招聘会已关闭，无法签到")
    if ev["status"] != "open":
        return _render("尚未开放", "该招聘会尚未开放签到")

    period = " / ".join(x for x in (str(ev["starts_at"] or ""), str(ev["ends_at"] or "")) if x)
    return _render(
        "确认入场",
        "",
        can_checkin=True,
        event_name=str(ev["name"] or ""),
        event_status=str(ev["status"] or ""),
        event_time=period or "以现场公告为准",
        short_id=short_id,
        event_id=event_id,
    )

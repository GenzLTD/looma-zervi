"""tspace 管理台只接待管理员。

api.szbolent.com 仍给小程序和鸿蒙用，不走这里。
"""
from __future__ import annotations

import bcrypt
from flask import current_app, g, jsonify, request

ADMIN_CONSOLE_HOSTS = frozenset({
    "tspace.genz.ltd",
    "tspace.szbolent.com",
})


def _reject_non_admin_login():
    """106 上登录由核进程处理，宿主必须在转发前拦住非管理员。

    密码不对时放行，让登录接口自己返回 401，避免暴露账号角色。
    """
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    if not email or not password:
        return None

    db = getattr(current_app, "_db", None)
    if db is None:
        return jsonify(error="server_error", message="database unavailable"), 500

    user = db.get_user_by_email(email)
    password_hash = (user or {}).get("password_hash") or ""
    if not user or not password_hash:
        return None
    try:
        matched = bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return None
    if not matched:
        return None
    if user.get("role") != "admin":
        return jsonify(error="forbidden", message="这个站点只对管理员开放"), 403
    return None


def request_host() -> str:
    raw = (request.host or "").split(",")[0].strip().lower()
    return raw.split(":")[0]


def is_admin_console_request() -> bool:
    return request_host() in ADMIN_CONSOLE_HOSTS


def enforce_admin_console():
    """管理台域名上，除登录和健康检查外，只放行管理员。"""
    if not is_admin_console_request():
        return None
    if request.method == "OPTIONS":
        return None

    path = request.path or "/"
    if path == "/health":
        return None
    if request.method == "POST" and path == "/v1/auth/login":
        return _reject_non_admin_login()
    if path == "/v1/auth/register":
        return jsonify(error="forbidden", message="这个站点不开放注册"), 403
    if not path.startswith("/v1/"):
        return None

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return jsonify(error="unauthorized", message="请先使用管理员账号登录"), 401

    from src.thomas_core.auth.decorators import _resolve_user
    from src.thomas_core.auth.jwt_handler import resolve_auth_token

    try:
        source, payload = resolve_auth_token(auth_header[7:])
    except Exception:
        return jsonify(error="unauthorized", message="请先使用管理员账号登录"), 401

    db = getattr(current_app, "_db", None)
    if db is None:
        return jsonify(error="server_error", message="database unavailable"), 500

    user = _resolve_user(db, source, payload)
    if not user:
        return jsonify(error="unauthorized", message="请先使用管理员账号登录"), 401
    if user.get("role") != "admin":
        return jsonify(error="forbidden", message="这个站点只对管理员开放"), 403

    g.user_id = user["id"]
    g.user_tier = user.get("tier", "free")
    g.user_role = user.get("role", "user")
    return None

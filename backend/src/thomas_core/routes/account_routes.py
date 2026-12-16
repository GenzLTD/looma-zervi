"""
Account lifecycle routes（US1 agc-release-readiness：端内账号注销）。

Endpoints:
  POST /v1/account/delete  - 注销当前账号（require_auth）：软删 + 匿名化 + 审计

注销语义（与隐私政策文本一致）：
  * users 行保留（软删）：email 改 `deleted+<id>@account.invalid`（保唯一），
    email_hash / password_hash / wechat_openid / supabase_uid 置空，name 清空，
    deleted_at 置当前时间 —— 账号标识立即匿名化，原邮箱/原密码/原 openid 全部失联；
  * 存量 JWT 不需要黑名单：`_resolve_user`（decorators.py）对 deleted_at 非 NULL
    的账号视同不存在 → 所有 require_auth 接口 401；
  * account_deletions 插审计行（email_before 脱敏存储），留存 ≥6 个月
    （不物理清除即满足）；
  * 幂等：首次注销后 token 即失效，重复注销在鉴权层必然 401，不产生新数据。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime

from flask import Blueprint, jsonify, g, current_app

from src.thomas_core.auth.decorators import require_auth

logger = logging.getLogger(__name__)

account_bp = Blueprint("account", __name__)


def _get_db():
    return current_app._db


def _mask_email(email: str | None) -> str:
    """脱敏邮箱：保留 local 部分前 2 字符 + 域名（如 be***@looma.test）。

    local 部分不足 2 字符时保留首字符；空邮箱返回空串。
    """
    email = (email or "").strip().lower()
    if not email or "@" not in email:
        return ""
    local, _, domain = email.partition("@")
    keep = local[:2] if len(local) > 2 else local[:1]
    return f"{keep}***@{domain}"


@account_bp.route("/delete", methods=["POST"])
@require_auth
def delete_account():
    """注销当前账号：事务内完成匿名化 + 审计，返回 {"ok": true, "deleted": true}。"""
    db = _get_db()
    if db is None:
        return jsonify(error="server_error", message="database unavailable"), 500

    uid = g.user_id
    user = db.get_user_by_id(uid)
    if not user:
        return jsonify(error="unauthorized", message="user not found"), 401
    if user.get("deleted_at"):
        # 已匿名化的账号：视同不存在（幂等 401，不产生新数据）
        return jsonify(error="unauthorized", message="account already deleted"), 401

    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    email_before_masked = _mask_email(user.get("email"))
    anonymized_email = f"deleted+{uid}@account.invalid"

    try:
        with db.get_conn() as conn:
            conn.execute(
                """UPDATE users
                   SET email = ?, email_hash = NULL, password_hash = NULL,
                       name = '', wechat_openid = NULL, supabase_uid = NULL,
                       deleted_at = ?, updated_at = datetime('now')
                   WHERE id = ?""",
                (anonymized_email, now, uid),
            )
            conn.execute(
                """INSERT INTO account_deletions
                   (id, user_id, email_before, requested_at, completed_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (str(uuid.uuid4()), uid, email_before_masked, now, now),
            )
    except Exception as e:
        logger.exception("[account] delete failed for user %s: %s", uid, e)
        return jsonify(error="server_error", message="account deletion failed"), 500

    # 合规审计轨迹（audit_logs，与 consents 同源实现）；失败不阻断注销结果
    try:
        from src.thomas_core.compliance.audit import get_audit_logger

        get_audit_logger().log_from_request(
            actor=uid,
            action="account_delete",
            resource_type="user",
            resource_id=uid,
            metadata={"anonymized": True},
        )
    except Exception as e:  # pragma: no cover - 审计尽力而为
        logger.warning("[account] audit log for deletion failed: %s", e)

    logger.info("[account] user %s deleted and anonymized", uid)
    return jsonify(ok=True, deleted=True)

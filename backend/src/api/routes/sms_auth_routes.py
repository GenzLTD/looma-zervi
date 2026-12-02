"""
SMS auth routes blueprint（招聘会服务 US1 - 手机号验证码登录/注册）
Ownership: szbenyx

Endpoints (Blueprint url_prefix=/v1/auth/sms):
  POST /v1/auth/sms/send-code - 下发验证码（60s 限流、30 分钟有效、重取作废旧码）
  POST /v1/auth/sms/login     - 验证码登录（验证校验、首验即注册、签发 looma JWT）

纪律：
- 不改 thomas_core 既有 auth_routes（邮箱/微信/华为登录零回归）；
- 验证码不落明文（sha256），会话进 sms_code_sessions 表（product_schema.sql T004）；
- 与既有账号体系互通：user_identities(provider='sms_phone') + get_or_create_user_by_identity，
  响应形状与 /v1/auth/login 对齐（access_token/token_type/expires_in/user）；
- 开发通道：非生产环境响应携带 dev_code（FR-012），生产环境仅日志。
"""
import hashlib
import logging
import random
import re
import uuid
from datetime import datetime, timezone, timedelta

from flask import Blueprint, request, jsonify, current_app

logger = logging.getLogger("looma.sms_auth")

sms_auth_bp = Blueprint("sms_auth", __name__)

_SHA_TZ = timezone(timedelta(hours=8))

# ── 常量 ──
CODE_TTL_MINUTES = 30          # 验证码 30 分钟有效
CODE_EXPIRES_SECONDS = CODE_TTL_MINUTES * 60
SEND_INTERVAL_SECONDS = 60     # 60s 内不可重复获取
CODE_LENGTH = 6

_CN_PHONE_RE = re.compile(r"^1\d{10}$")


def _now() -> datetime:
    return datetime.now(_SHA_TZ)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S%z")


def _db():
    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    return DatabaseManager(db_path)


def _is_dev_channel() -> bool:
    """开发/测试环境下发 dev_code（FR-012 开发通道）。"""
    flask_env = (current_app.config.get("FLASK_ENV") or "").lower()
    if flask_env in ("development", "testing"):
        return True
    if current_app.config.get("TESTING"):
        return True
    return False


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _normalize_phone(region: str, phone: str) -> str | None:
    """归一化手机号为身份标识；非法返回 None。

    cn:           11 位大陆手机号 → +86<phone>
    hmt_overseas: 用户输入含国际区号（去空格/横线后 6~20 位数字）→ +<phone>
    """
    region = (region or "cn").strip().lower()
    digits = re.sub(r"[\s\-()]", "", phone or "")
    if region == "cn":
        if not _CN_PHONE_RE.match(digits):
            return None
        return f"+86{digits}"
    if region == "hmt_overseas":
        cleaned = digits.lstrip("+")
        if not re.match(r"^\d{6,20}$", cleaned):
            return None
        return f"+{cleaned}"
    return None


def _masked_phone(normalized: str) -> str:
    """展示用掩码（138****5745）。"""
    digits = re.sub(r"\D", "", normalized)
    if len(digits) >= 7:
        head = digits[-11:-7] if len(digits) > 11 else digits[:-4]
        tail = digits[-4:]
        return f"{head}****{tail}"
    return "用户"


# ── Endpoints ──


@sms_auth_bp.route("/send-code", methods=["POST"])
def send_code():
    """下发验证码：60s 限流、30 分钟有效、重取作废旧码、开发通道回带 dev_code。"""
    data = request.get_json(silent=True) or {}
    region = (data.get("region") or "cn").strip().lower()
    phone_raw = (data.get("phone") or "").strip()

    normalized = _normalize_phone(region, phone_raw)
    if normalized is None:
        return jsonify(error="bad_request", message="请输入正确的手机号"), 400

    now = _now()
    db = _db()
    with db.get_conn() as conn:
        # 60s 限流：取该手机号最近一次下发（无论是否已用）
        row = conn.execute(
            """SELECT sent_at FROM sms_code_sessions
               WHERE phone = ? ORDER BY sent_at DESC LIMIT 1""",
            (normalized,),
        ).fetchone()
        if row:
            try:
                last_sent = datetime.fromisoformat(row["sent_at"])
            except ValueError:
                last_sent = None
            if last_sent and (now - last_sent).total_seconds() < SEND_INTERVAL_SECONDS:
                wait = int(SEND_INTERVAL_SECONDS - (now - last_sent).total_seconds())
                return jsonify(
                    error="rate_limited",
                    message=f"发送过于频繁，请{wait}秒后再试",
                    retry_after=wait,
                ), 429

        # 重取作废旧码
        conn.execute(
            "UPDATE sms_code_sessions SET used = 1 WHERE phone = ? AND used = 0",
            (normalized,),
        )

        code = "".join(random.choice("0123456789") for _ in range(CODE_LENGTH))
        conn.execute(
            """INSERT INTO sms_code_sessions (id, phone, region, code_hash, expires_at, sent_at, used)
               VALUES (?, ?, ?, ?, ?, ?, 0)""",
            (
                str(uuid.uuid4()),
                normalized,
                region,
                _hash_code(code),
                _iso(now + timedelta(minutes=CODE_TTL_MINUTES)),
                _iso(now),
            ),
        )

    # 开发通道：日志始终记录（脱敏手机号），非生产环境响应回带 dev_code
    logger.info("[sms] code sent to %s region=%s", _masked_phone(normalized), region)
    payload = {
        "ok": True,
        "expires_in": CODE_EXPIRES_SECONDS,
        "interval": SEND_INTERVAL_SECONDS,
    }
    if _is_dev_channel():
        payload["dev_code"] = code
    return jsonify(payload)


@sms_auth_bp.route("/login", methods=["POST"])
def sms_login():
    """验证码登录/注册：校验通过 → 首验即注册（user_identities provider=sms_phone）→ 签发 JWT。"""
    data = request.get_json(silent=True) or {}
    region = (data.get("region") or "cn").strip().lower()
    phone_raw = (data.get("phone") or "").strip()
    code = (data.get("code") or "").strip()

    normalized = _normalize_phone(region, phone_raw)
    if normalized is None:
        return jsonify(error="bad_request", message="请输入正确的手机号"), 400
    if not code:
        return jsonify(error="bad_request", message="请输入验证码"), 400

    now = _now()
    db = _db()
    with db.get_conn() as conn:
        row = conn.execute(
            """SELECT id, code_hash, expires_at, used FROM sms_code_sessions
               WHERE phone = ? AND used = 0 ORDER BY sent_at DESC LIMIT 1""",
            (normalized,),
        ).fetchone()

    if row is None:
        return jsonify(error="code_not_found", message="验证码错误或已过期"), 401

    try:
        expires_at = datetime.fromisoformat(row["expires_at"])
    except ValueError:
        return jsonify(error="code_expired", message="验证码已过期，请重新获取"), 401
    if now >= expires_at:
        # 过期码标记作废，避免反复命中
        with db.get_conn() as conn:
            conn.execute("UPDATE sms_code_sessions SET used = 1 WHERE id = ?", (row["id"],))
        return jsonify(error="code_expired", message="验证码已过期，请重新获取"), 401

    if _hash_code(code) != row["code_hash"]:
        return jsonify(error="code_invalid", message="验证码错误"), 401

    # 校验通过：标记已用（一次性）
    with db.get_conn() as conn:
        conn.execute("UPDATE sms_code_sessions SET used = 1 WHERE id = ?", (row["id"],))

    # 首验即注册；与既有账号体系互通（provider=sms_phone 身份）
    user, created = db.get_or_create_user_by_identity(
        provider="sms_phone",
        provider_uid=normalized,
        name=_masked_phone(normalized),
        metadata_json='{"region": "%s"}' % region,
    )
    if created:
        logger.info("[sms] first-verify registration for %s", _masked_phone(normalized))

    from src.thomas_core.auth.jwt_handler import sign_token_for_user

    token = sign_token_for_user(db, user["id"])
    return jsonify(
        access_token=token,
        token_type="bearer",
        expires_in=current_app.config["JWT_EXPIRY_HOURS"] * 3600,
        created=created,
        user={
            "id": user["id"],
            "email": user.get("email"),
            "name": user.get("name", ""),
            "tier": user.get("tier", "free"),
            "role": user.get("role", "user"),
            "phone": _masked_phone(normalized),
        },
    )

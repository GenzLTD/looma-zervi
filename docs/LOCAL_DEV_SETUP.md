# looma-zervi 本地开发基线（G-P0 · Dell Win11）

> 状态：2026-12-07 本机已跑通。本文只记录**本机可复核**的事实；Mac / HUAWEI 的 IDE 语料与 E2E 证据不在此复现、不拼凑。

## 1. 解释器与 venv

ServBay 的 `python.cmd` shim 指向不存在的 `current` 版本，不要用它。直接用 3.12 实体解释器：

```bash
PY="D:/ServBay/packages/python/3.12/python.exe"
"$PY" --version                    # Python 3.12.10
"$PY" -m venv backend/.venv
backend/.venv/Scripts/python.exe --version
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
```

`.venv`、`backend/.env`、`data/` 均已在 `.gitignore` 中，不会进 git。

## 2. 本地配置

```bash
cp backend/.env.example backend/.env
```

本机最小改动：`SECRET_KEY` / `JWT_SECRET` 填本地随机值；保持 `CHROMA_MODE=local`、`DATABASE_PATH=data/looma.db`、`EXTERNAL_SIGNAL_ENABLED=false`；`LLM_PROVIDER_ORDER` 改为 `deepseek`（无本地 Ollama 时不探测 11434）。密钥只写本地 `.env`。

## 3. 建库与启动检查

数据库在第一个请求进入时自动建表。用测试客户端触发即可，不需要先起外部服务：

```bash
cd backend
./.venv/Scripts/python.exe - <<'PY'
import os
from dotenv import load_dotenv
load_dotenv(".env")
from src.app import create_app
app = create_app("development")
c = app.test_client()
r = c.get("/v1/timeline")
print(r.status_code, r.get_json(silent=True))
print(app.config["DATABASE_PATH"], os.path.exists(app.config["DATABASE_PATH"]))
PY
```

实测输出：`401 {'error': 'unauthorized', ...}`，`data/looma.db exists = True`（约 1.2 MB）。401 是正确的门控响应，不是 500。

## 4. 测试基线与已知阻塞

核心三包（G-P0 / G-P1 / G-P2 相关）在本机 venv 下全过：

```bash
cd backend
./.venv/Scripts/python.exe -m pytest \
  tests/test_derived_profile.py \
  tests/test_external_signal.py \
  tests/test_timeline.py \
  tests/test_harmony_timeline_instrumentation.py -q
# 29 passed in ~44s
```

全量串跑 `pytest tests -q` 在 **约 15% 处挂起**（最后可见 `test_closed_loop.py::test_game_profile_returns_mission_ids` PASSED，下一项未输出）；加 `timeout 180s` 退出码 124。单独跑该测试及其后续 `test_credit_check_requires_consent_then_succeeds` 均通过，判定为**测试间状态耦合/串行挂起**，登记为待定位项，不绕过、不假装全绿。

## 5. 语料边界

Dell 本机无 Cursor 记忆目录。G-P2 的真实语料只在 Mac / HUAWEI；本机只能做两件事：

- 用合成 fixture 跑 `import_cursor_transcripts.py --source-dir ... --dry-run` 验证解析/脱敏/分块契约（2 会话 / 4 轮 / 2 块，入库 0）。
- 跑 looma 侧 `test_external_signal.py` 验证 PII 禁写键、周幂等、默认关与 413 超限。

真实端到端证据以 HUAWEI 单机 PASS 为准；三批证据不互认、不拼凑。

## 6. 后续

- 定位全量串行挂起项并修复，再恢复「45 项全绿」口径。
- Mac / HUAWEI 在本机按上述方式建 venv 后，对其真实语料做构建与端到端复验。

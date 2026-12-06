# Owner 合并收口记录 · 持续行为画像联合计划

> 日期：2026-12-07
> 依据：用户授权「以 owner 身份消除阻断，执行合并」及「本地完成后 commit + push，Mac / HUAWEI 本地构建验证」。
> 性质：owner 裁决记录，不替代成员 PR review；后续 PR 仍按 `docs/GROWTH_PR_REVIEW_CHECKLIST.md` 执行。

## 1. 三 PR 合并

| 顺序 | PR | merge commit | 说明 |
|---|---|---|---|
| 1 | looma #62 | `def1ad5` | G-P1 派生画像，`get_growth()` 脱离 `compute_growth_stub` |
| 2 | looma #61 | `8216a6d` | G-P2 外部行为信号，payload 仅六计数键 |
| 3 | gfcc #8 | `242c712` | Cursor 导入链去硬编码，时间戳解析去 locale 依赖 |

`#61/#8` 的历史 `CHANGES_REQUESTED` 经 owner 在 PR 内说明消解并以 owner 身份批准；两仓 main 未受分支保护、合并前 `mergeStateStatus=CLEAN`。owner 操作账号 `szpeter2026`，完成后切回 `zervi-genz`。

## 2. 合并后复跑

| 包 | 结果 |
|---|---|
| looma `test_derived_profile` + `test_external_signal` + `test_timeline` | 23 passed |
| gfcc libs（ethos + tenet） | 26 passed |
| gfcc kernel | 248 passed |
| gfcc contracts | OK（14 schema / 12 `$ref`） |
| gfcc post-merge CI | success（含 build-images） |

远端核对：合并后 `timeline_routes.py` 无 `compute_growth_stub`，`too_many_sessions` 仍在；gfcc `--source-dir` 与固定英文月份解析已落 main。

## 3. 本机 G-P0 收口

- ServBay Python **3.12.10** 实体解释器建 `backend/.venv`，依赖安装完成。
- 本地 `.env` 从模板复制，密钥随机化；`CHROMA_MODE=local`、`DATABASE_PATH=data/looma.db`、`EXTERNAL_SIGNAL_ENABLED=false`。
- 第一个请求触发自动建表：`GET /v1/timeline → 401`，`data/looma.db` 存在（约 1.2 MB）。
- 核心四文件 `pytest`：**29 passed**。
- 全量串行 `pytest tests -q` 在约 15% 处挂起（超时退出码 124）；涉事测试单跑通过，登记为测试间状态耦合待定位，**不绕过、不假装全绿**。

详见 `docs/LOCAL_DEV_SETUP.md`。

## 4. 证据边界

- **HUAWEI**：145 JSONL → Chroma 正式入库 4613 向量 → bridge `events_written=10` → timeline/growth `event_count=10` → 幂等仍 10，**单机闭合 E2E PASS**。
- **Mac**：337 JSONL → 226 会话 → 17 周；exit 134 阶段归因（SIGABRT / C++ 析构，5839 已落盘未回滚）；同进程读回 + 派生画像证据。**仅补充，不拼凑**。
- **Dell**：无 Cursor 记忆；只做合成 fixture dry-run（2 会话 / 4 轮 / 2 块）与 looma 契约测试。

三批证据不互认、不拼凑。

## 5. 遗留与下一步

- `exit 134` 仅阶段归因，非根因修复。
- looma `deploy-106` 在合并后仍 failure 于「钉版必须是已验收的核」，但 12-02 / 12-03 main push 同样失败，**非本次引入**。
- 全量测试串行挂起待定位。
- G-P3 前端分支开发完成后，由 Mac / HUAWEI 做本地构建验证；owner 不自行合并。
- G-P4 清单固化到后续每个 PR。

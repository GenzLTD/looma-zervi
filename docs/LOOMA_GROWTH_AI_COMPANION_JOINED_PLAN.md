# looma-zervi 职业成长 AI 伴侣 · 持续行为画像联合实施计划

> **文档状态：** **已采纳**（owner 2026-12-07 裁决）。G-P1 / G-P2 三张 PR 已按 `#62 → #61 → #8` 合并并复跑通过；执行记录见 `docs/OWNER_MERGE_CLOSEOUT_2026-12-07.md`（随本分支提交）与第 11 节。
> **整理日期：** 2026-11-30
> **状态更新（2026-12-07）：** 原备稿附注中「三张 PR 都还开着」已失效：looma #62 `def1ad5`、looma #61 `8216a6d`、gfcc #8 `242c712` 均已合并。原文实测环境与开放问题保留，裁决填在第 8 节。
> **主仓：** `F:\GenzLTD_org_backup_github\looma-zervi`（remote `git@github-szbenyx:GenzLTD/looma-zervi.git`，分支 `main`，当前工作区干净）
> **协作仓：** `F:\GenzLTD_org_backup_github\gfcc`（DemoPeter 位于 `services\demopeter`）
> **实测环境：** Dell Win11；ServBay Python 3.12.10 在 `D:\ServBay\packages\python\3.12\python.exe`，但 `D:\ServBay\bin\python.cmd` shim 指向不存在的 `current` 版本
> **方法真源：** `looma-zervi/docs/TIMELINE_EVENT_MODEL.md` · `backend/contracts/timeline.v1.json`
> **PR 纪律：** 每个工作包单独 feature branch → PR → 成员 review → merge；禁止直推 main；禁止绕过 review

---

## 0. 一句话定位

把「一次性人格测评」降级为冷启动先验，用用户真正拥有的职业行为时间线持续更新画像——画像不是测出来的报告，而是从时间线上**浮现**的派生视图。这是 looma-zervi「职业成长 AI 伴侣」定位的产品内核，不是新增一个测评功能。

---

## 1. 为什么做：问题定义

| 问题 | 证据 |
|---|---|
| 一次书面答题不可靠 | 自陈量表受答题时情绪与社会赞许性偏差影响；同一套模板产出通用描述（见王钦峰/王欢 DISC 报告共用文案） |
| 静态标签不反映成长 | 人格快照一旦生成基本不变，无法体现用户能力、动机与行为的变化 |
| 现有信号被浪费 | 已有 quiz / match / ask / share / resume 行为，但 `product_events` 是漏斗埋点，不当画像证据 |
| 画像不能自动决策 | 个保法第 24 条要求说明权与拒绝权；欧盟 AI Act 第 5 条禁止职场/教育场景情绪推断 |

**结论：** 需要的不是"更准的测评"，而是「行为事件 → 证据链 → 置信度 → 用户可校正」的持续闭环。

---

## 2. 现况实测：纠正与资产

### 2.1 必须先纠正的认知偏差

| 此前认知 | 本机实测 | 影响 |
|---|---|---|
| FastAPI + PostgreSQL + pgvector | **Flask + SQLite(WAL) + ChromaDB**，Supabase 只做认证；`requirements.txt` 无 psycopg/pgvector | 不需要起 PostgreSQL；ServBay 的 PG16（含 `vector.control`）不是前置条件 |
| ServBay Ollama 是地基 | 11434 端口无监听，且 `LLM_PROVIDER_ORDER=openai,deepseek,ollama`，本地推理可选 | 先跑通云端 LLM 或 stub，Ollama 后接 |
| IDE 语料在 `F:\RAG_Corpus` | `IDE_Chats`、`Codebase` 两个目录均 **0 文件**，DemoPeter 导入源路径 `C:\Users\HUAWEI\.cursor\projects\` 本机不存在 | 解析链现成，缺的是把原始数据从旧机/Mac 拷回 |
| 要新建时间线数据模型 | 契约、建表、API、前端壳**都已落地** | 省掉从零设计，直接补派生层 |

### 2.2 已就绪资产（可直接复用，不要重写）

| 层 | 资产 | 锚点 |
|---|---|---|
| 方法论契约 | `TIMELINE_EVENT_MODEL.md`：人格测评=`initial_hypothesis`（活跃月数衰减 1.0→0.1）；append-mostly；画像为派生视图；默认 visibility=private | `docs/TIMELINE_EVENT_MODEL.md` |
| 机器契约 | `timeline.v1.json`：枚举、幂等键 `(user_id, source_system, source_ref, event_kind)`、禁写 PII 字段、8 个 API | `backend/contracts/timeline.v1.json` |
| 数据层 | `timeline_events` 建表 + 索引；`insert_timeline_event` 幂等 upsert；`list_timeline_events` cursor 分页 | `backend/src/db/manager.py:1046 / 3978 / 4066` |
| 事件写入 | `sanitize_payload`（PII 剥离 + 2000 字截断）、`hypothesis_weight_cap`、quiz/check_in/share/match/resume/learning/interaction 记录函数、历史 backfill、L1 摘要 | `backend/src/timeline/events.py`（23.6 KB） |
| API | `/v1/timeline` 全套：GET / events POST / PATCH / DELETE / growth / bridge/backfill / **export** / **delete me** | `backend/src/api/routes/timeline_routes.py`（7.8 KB） |
| 前端 | 路由常量 TIMELINE / TIMELINE_GROWTH / TIMELINE_EVENTS；`TimelineScreen.tsx`；`shared-core/src/types/timeline.ts` | `frontend/packages/...` |
| 测试 | 45 个测试文件，含 `test_timeline.py`、`test_harmony_timeline_instrumentation.py`、`test_personality_beacon.py` | `backend/tests/` |
| IDE 导入链 | `import_cursor_transcripts.py` + `cursor_parser.py` → Chroma `cursor_conversations`；`CursorSession` 含 first/last_timestamp、session_id、turn_count；`query_logs(created_at)` | `gfcc/services/demopeter/scripts/` |
| MCP 接口 | FastMCP 暴露 `kb_stats / kb_search / kb_ask / kb_import` | `gfcc/services/demopeter/static/src/mcp_server.py` |

### 2.3 四个真缺口

| # | 缺口 | 现状 | 归类 |
|---|---|---|---|
| G1 | `derived_profiles` 未建表 | **已闭合**：#62 已建表并落 main，`growth` 不再走 stub | 已合并 |
| G2 | 贝叶斯更新/证据聚合层缺失 | **已部分闭合**：#62 实现证据聚合与置信度、证据引用；严格逐条贝叶斯更新仍列后续版本 | 进行中 |
| G3 | IDE 行为源本地无数据 | **不阻塞**：真实语料在 Mac / HUAWEI，HUAWEI 单机 E2E 已闭合；Dell 只做合成 fixture 与契约验证 | 已缓解 |
| G4 | Python 环境不可用 | **已收口**：Dell 用 ServBay 3.12 建 venv、`.env`、`data/looma.db`，见 `docs/LOCAL_DEV_SETUP.md` | 已收口 |

**判定（2026-12-07）：G1/G4 已闭合，G2 主体落地，G3 由 HUAWEI E2E 缓解；剩余工作转入 G-P3 前端与 G-P4 治理。**

---

## 3. 目标与非目标

| 目标 | 非目标 |
|---|---|
| 让 `/v1/timeline/growth` 从诚实桩变成真实派生画像 | 再造一套测评问卷或人格标签体系 |
| 画像输出带置信度、证据链、可解释理由 | 用画像自动决定录用/淘汰/权限 |
| 站内行为先跑通，IDE 行为源按数据到位再接 | 等待 IDE 语料到位才开始动工 |
| 用户可查看、修正、删除自己的画像数据 | 采集表情/语音情绪等敏感推断 |
| 全链路本地可运行、可测、可评审 | 产品化上线或对外发布 |

---

## 4. 设计原则（沿用契约，不另立）

1. **漏斗事件 ≠ 行为证据 ≠ 职业时间线**：三者可同源触发，表与语义必须分开。
2. **人格是假设，不是结论**：quiz 结果写 `initial_hypothesis`，权重随活跃月数衰减到 0.1。
3. **画像从时间线浮现**：先有 append-mostly 事件，再派生 skill / growth / motivation 视图。
4. **禁止伪精确**：数据稀疏时明确返回 `confidence=low`，不编造画像。
5. **PII 零写入**：email / phone / id_card / token / resume_fulltext 等键由 `sanitize_payload` 剥离，新增字段同样受限。
6. **用户拥有数据**：默认 private，`/export` 可导出，`/me` 可软删，修正走 `superseded_by` 链。

---

## 5. 工作包（WBS）

### G-P0 · 环境与可运行基线（无依赖，可立即开工）

| 步骤 | 动作 | 验收 |
|---|---|---|
| 1 | 绕开坏 shim：直接用 `D:\ServBay\packages\python\3.12\python.exe -m venv` 建本地 venv；或修正 `python.cmd` 指向 3.12 | `python --version` 输出 3.12.10 |
| 2 | `pip install -r backend/requirements.txt` | 无安装错误；`pytest --version` 可用 |
| 3 | `cp backend/.env.example backend/.env`；本地设置 `CHROMA_MODE=local`、`DATABASE_PATH=data/looma.db`、`LLM_PROVIDER_ORDER=deepseek,ollama` 或 stub；密钥只填本地 | `.env` 不进 git |
| 4 | 启动 Flask（`FLASK_PORT=5200`），确认 `data/looma.db` 自动建表 | `/v1/timeline` 返回 401/空列表而非 500 |
| 5 | 跑全量 45 个测试，重点 `test_timeline.py` | 全绿；失败项登记而非绕过 |

**产出：** 环境搭建说明（含 shim 修复步骤）写入 `docs/LOCAL_DEV_SETUP.md`。

### G-P1 · 派生画像层（依赖 G-P0）

| 步骤 | 动作 | 锚点 |
|---|---|---|
| 1 | 按契约建 `derived_profiles` 表：`user_id` PK、skill_vector_json、growth_curve_json、motivation_pattern_json、data_density、confidence_overall、hypothesis_weight、computed_at、version | `backend/src/db/manager.py`（参照 timeline 段） |
| 2 | 实现证据聚合器：按 `(user_id, event_kind)` 读 active 事件，按 `signal_quality`/`weight_role`/`confidence` 加权；hypothesis 权重取 `hypothesis_weight_cap(active_months)` | `backend/src/timeline/` 新模块 |
| 3 | 用 `superseded_by` 链剔除被修正事件；`status='deleted'` 一律不计入 | 同上 |
| 4 | `GET /v1/timeline/growth` 从 stub 切到派生层；稀疏仍返回 `confidence=low`，附 `evidence_refs` | `timeline_routes.py:128` |
| 5 | 单测：空数据 / 稀疏数据 / 有 hypothesis + observed 混合 / 软删后重算 四种场景 | `backend/tests/test_derived_profile.py` |

**验收：** 构造 3 个用户的 fixture，派生画像可重算、可解释、软删后正确剔除；API 响应含置信度与证据引用。

### G-P2 · 行为源接入（依赖 G-P0；数据到位后启动）

| 步骤 | 动作 | 验收 |
|---|---|---|
| 1 | 确认 IDE 原始语料所在机器与路径（旧机 `C:\Users\HUAWEI\.cursor\projects\` 或 Mac），拷回本机只读目录 | 样本 JSONL 可读，含时间戳 |
| 2 | 用现成 `import_cursor_transcripts.py --dry-run` 预览，确认解析与脱敏 | 不写入、能统计 session 数 |
| 3 | 正式导入 Chroma `cursor_conversations` | session_id 去重生效，`--force` 可控 |
| 4 | 新增 `external_signal` 事件写入 `timeline_events`（契约中 phase1_stub，需显式开启）：`source_system=external`、`signal_quality=external`、`confidence` 低于自评 | 幂等键生效，重复导入不产生重复事件 |
| 5 | `query_logs(created_at)` 按周聚合为行为密度信号 | 不写入任何对话原文或 PII |

**验收：** 一个真实 session 从 JSONL → Chroma → timeline event → growth 输出，全链路可追溯且不落原文。

### G-P3 · 前端可视化与用户校正（依赖 G-P1）

| 步骤 | 动作 |
|---|---|
| 1 | `TimelineScreen.tsx` 增加"成长视图"页签，展示趋势 + 置信度 + 证据链 |
| 2 | 事件修正入口走 `PATCH /v1/timeline/events/{id}` 与 `supersede`，不新增删除接口 |
| 3 | "数据不足"提示与 `confidence=low` 对齐，禁止伪精确图表 |
| 4 | 导出/删除入口接现有 `/export`、`/me?confirm=yes` |

### G-P4 · 合规与治理（贯穿全程）

| 步骤 | 动作 |
|---|---|
| 1 | 新增字段全部过 `sanitize_payload` 禁写键检查；PR 中逐项核对 |
| 2 | 画像仅作辅助建议，产品文案禁止"自动决定录用/淘汰"表述 |
| 3 | 不采集表情、语音、生物识别、行踪类信号（欧盟 AI Act 第 5 条禁令；国内个保法第 28/29 条敏感信息单独同意） |
| 4 | 用户可见：置信度、证据来源、修正与撤回方式 |
| 5 | 组织成员评审清单：隐私评审 + 测试评审各一人签字 |

---

## 6. 分工建议（角色待成员认领）

| 角色 | 负责工作包 | 交付物 | 认领人 |
|---|---|---|---|
| 环境/工程 | G-P0 | venv、依赖、本地启动说明、测试基线 | 待认领 |
| 后端/数据 | G-P1 | `derived_profiles` 表、聚合器、growth API 切换 | 待认领 |
| 数据/语料 | G-P2 | 语料定位与拷回、导入链复用、external_signal 写入 | 待认领 |
| 前端 | G-P3 | 成长视图、修正与导出入口 | 待认领 |
| 合规/评审 | G-P4 | 隐私检查清单、PR review 签字 | 待认领 |
| 统筹 | 全部 | 进度跟踪、阻塞裁决、PR 合并节奏 | 待认领 |

**协作约定：**

- 每个工作包一个 feature branch，命名 `feat/growth-{包号}-{简述}`（如 `feat/growth-p1-derived-profiles`）
- PR 描述必须含：改了什么、验证了什么、验收截图或测试输出、未做项
- 至少 1 名非作者成员 review 通过再合并；作者不自行 merge
- 阻塞项在文档第 8 节登记，不私下绕过

---

## 7. 进度跟踪

| 工作包 | 状态 | 负责 | 阻塞 |
|---|---|---|---|
| G-P0 环境与基线 | 已收口 | Dell（本机） | venv / `.env` / `data/looma.db` / `docs/LOCAL_DEV_SETUP.md` 已落地；核心 29 项通过。全量串跑约 15% 处挂起，已登记待定位，不绕过 |
| G-P1 派生画像层 | 已验收 | 后端/数据 | [looma#62](https://github.com/GenzLTD/looma-zervi/pull/62) 已合并 `def1ad5`；三用户隔离 / 软删 / 稀疏 / 混合测试通过 |
| G-P2 行为源接入 | 已验收 | 数据/语料 | [looma#61](https://github.com/GenzLTD/looma-zervi/pull/61) `8216a6d`、[gfcc#8](https://github.com/GenzLTD/gfcc/pull/8) `242c712` 已合并；HUAWEI 单机 E2E PASS；exit 134 仅阶段归因 |
| G-P3 前端可视化 | 进行中 | 前端 | 依赖 G-P1 已解除；分支 `feat/growth-p3-growth-view` 开发中，完成后由 Mac / HUAWEI 做构建验证 |
| G-P4 合规治理 | 进行中 | 合规/评审 | 三张 PR 隐私签字与非作者 review 已达标；评审清单见 `docs/GROWTH_PR_REVIEW_CHECKLIST.md` |

状态取值：`待启动 / 进行中 / 待评审 / 已合并 / 阻塞`。

---

## 8. 开放问题（需组织裁决）

| # | 问题 | 建议 |
|---|---|---|
| Q1 | 在 main 上新开 feature branch，还是另起工作目录？ | 建议 feature branch，工作区保持干净，与现有 PR 流程一致 |
| Q2 | IDE 语料实际在哪台机器、什么路径？ | 旧机路径 `C:\Users\HUAWEI\.cursor\projects\` 已失效；请提供 Mac 或备份位置 |
| Q3 | 派生画像算法版本如何演进？ | 契约已有 `version` 字段；首次定 `growth-v1`，后续变更升版并保留旧结果可追溯 |
| Q4 | 是否引入 pgvector？ | 现阶段不需要；SQLite + Chroma 足够跑通闭环，等有明确性能证据再评估 |
| Q5 | 画像结果是否对 B 端可见？ | 暂不；沿用 visibility 默认 private 与 L1/L2/L3 授权机制，单独评审后再开 |

**Owner 裁决（2026-12-07）：** Q1 **沿用 feature branch**，不开独立工作目录；Q2 **不强制把 Cursor 原文拷回 Dell**，Mac / HUAWEI 为真实数据源，Dell 只跑合成 fixture 与契约测试，如需集中仅导出脱敏 manifest（`session_id` / `timestamp` / `turn_count` / `project`）；Q3 首版定 **`growth-v1`**，后续升版并保留旧结果；Q4 **不引入 pgvector**；Q5 **B 端不可见**，维持 `private` 与 L1/L2/L3 授权。

---

## 9. 风险登记

| 风险 | 等级 | 缓解 |
|---|---|---|
| IDE 语料长期不到位，G-P2 无法验收 | 已缓解 | HUAWEI 单机 E2E PASS（145 JSONL → Chroma 4613 → timeline/growth 10）；Mac 证据仅补充，三批不拼凑 |
| 画像串味成"自动评价" | 高 | 设计原则第 2/4 条写进 PR 清单；产品文案评审 |
| PII 通过 payload 泄漏 | 高 | `sanitize_payload` 禁写键 + PR 人工核对 + 软删链 |
| 旧记忆导致重复造轮子 | 中 | 开工前必读本计划第 2 节与 `TIMELINE_EVENT_MODEL.md` |
| 测试全绿但行为语义错 | 中 | 用 3 个 fixture 做人工验收，不只看测试通过 |

---

## 10. 附录：关键路径速查

| 用途 | 路径 |
|---|---|
| 主仓 | `F:\GenzLTD_org_backup_github\looma-zervi` |
| 方法真源 | `looma-zervi\docs\TIMELINE_EVENT_MODEL.md` |
| 机器契约 | `looma-zervi\backend\contracts\timeline.v1.json` |
| 事件实现 | `looma-zervi\backend\src\timeline\events.py` |
| 数据层 | `looma-zervi\backend\src\db\manager.py` |
| API | `looma-zervi\backend\src\api\routes\timeline_routes.py` |
| 前端壳 | `looma-zervi\frontend\packages\planetx\src\features\timeline\TimelineScreen.tsx` |
| DemoPeter | `F:\GenzLTD_org_backup_github\gfcc\services\demopeter` |
| IDE 导入链 | `demopeter\scripts\import_cursor_transcripts.py` |
| Python 解释器 | `D:\ServBay\packages\python\3.12\python.exe` |
| 语料空目录 | `F:\RAG_Corpus\IDE_Chats`、`F:\RAG_Corpus\Codebase` |

---

## 11. 合并后收口（2026-12-07）

| 事项 | 结果 |
|---|---|
| 合并顺序 | looma #62 `def1ad5` → looma #61 `8216a6d` → gfcc #8 `242c712` |
| 合并后复跑 | looma 三包 23 passed；gfcc libs 26 / kernel 248 / contracts OK；gfcc CI success |
| 本机 G-P0 | venv / `.env` / `data/looma.db` / `docs/LOCAL_DEV_SETUP.md` 落地；核心 29 passed；全量串跑挂起待定位 |
| 双机验证 | Mac / HUAWEI 用各自真实语料做本地构建与端到端复验；owner 不代签、不代跑 |
| 后续 PR 纪律 | 每 PR 必附 `docs/GROWTH_PR_REVIEW_CHECKLIST.md` 六项核对 + 1 名非作者 review + 1 名独立成员隐私签字 |

> **评审提示：** 本稿按本机 2026-11-29/30 实测写成，2026-12-07 按合并后事实更新状态与裁决。评审重点放在第 2.1 节认知纠正、第 5 节 WBS 边界、第 8 节开放问题裁决。

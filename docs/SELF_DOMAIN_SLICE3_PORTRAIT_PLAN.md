# 自我域切片 3 方案：T 空间画像（叙事化 MBTI 结果页）

> v0.2 · 2026-11-20 · 基于 PLANETX_SIX_DOMAIN_TERMINAL_ROLLOUT §4 切片 3 行
> 状态：**已交付**（后端 looma `29f784e`、终端 PlanetX `82597ca`，2026-11-20 验收通过）

---

## 0. 范围

出口 = **T 空间画像**：自我域走完 →「走进你的 T 空间」→ TSquarePortraitPage。与 QuizGamePage 表单版**双入口并存**（不动表单版）。

## 1. 底座现状（已核实）

- **tatha `POST /v1/mbti`**（网关 3333 → 8010，不鉴权，实测 200）：三态 `ok/partial/insufficient`；字段：mbti_type、confidence、四维分差（±100）、16 型花语+traits、16 型职业表（suitable_careers/work_style/strengths/growth_areas）、keywords、mbti_indicators（每维百分比）
- **分析器诚实纪律**：不猜类型、置信度不设下限、partial 不附花语职业——画像页必须三态降级，不硬凑类型
- **空检测 bug（本切片修复）**：`act1_make_choice` 把 imprint_name（「自我定义」）记入 engine history，而 MBTI 拒绝者检测匹配 choice label 关键词（「拒绝」「不是我」）→ **从 act1 终端走域永远触发不了**；且 act1 路由不调 `detect_strategies`
- DB 已备：`emergent_strategy_log` 表 + `get_emergent_strategies(user_id)`；缺 GET 端点

## 2. 后端改动（looma，最小三处）

1. `act1_state_machine.make_choice`：result 增补 `choice_label`（step3 + step7 两处，additive）
2. `narrative_routes.act1_make_choice`：
   - `engine.record_choice` 改传 `choice_label`（fallback imprint_name）——拒绝者检测从此可触发
   - choice 后调 `detect_strategies` + `log_emergent_strategy`（与 /engine/choice 路由对齐）
   - `log_narrative_event` metadata 增补 `choice_label`（审计可查）
3. 新增 `GET /v1/narrative/engine/emergent-strategies`（optional_auth）：返回当前用户 DB 持久化的策略列表——画像页拒绝者回声的数据源

## 3. 终端改动

**TSquarePortraitPage（新页）**：
- 顶部**拒绝者回声卡**（仅 emergent strategies 含 `mbti_rejector` 时出现）：「你两次拒绝了镜子里的标签。T 空间不给你贴新的。」——隐藏路径叙事接住
- **自述输入卡**：TextArea「用几句话描述你做事的方式」+ 分析按钮（≥20 字门槛对齐 MIN_TEXT_LENGTH，前端先提示）
- **画像结果卡三态**：
  - `ok`：类型大字 + 花语名 + traits chips + 四维双色条（mbti_indicators 百分比，E↔I/S↔N/T↔F/J↔P）+ **张力卡**（strengths ↔ growth_areas 对置，rollout「可见类型与张力」）+ 职业方向（suitable_careers + work_style）
  - `partial`：「有些维度还没照出来」+ 已确定轴展示 + X 轴说明，不显示花语职业
  - `insufficient`：「T 空间还没有照出你的形状」+ 引导语（描述做事方式，再试一次）
- 结果留页不留档（不写 game_profiles/timeline）：本页是叙事出口的一次照镜子，表单版测评归 QuizGamePage 体系

其余：NarrativeDomainPage done 分支 + 自我域出口；DomainGate 解锁自我域；apiRoutes（MBTI_ANALYZE / NARRATIVE_EMERGENT_STRATEGIES）；types/mbti.ets + MbtiApi；`sp_*` 双语文案 ~28 键；main_pages 注册。

## 4. 验收

1. **空检测修复**：走两次自我域都选「拒绝。这不是我。」→ `emergent_strategy_log` 出现 `mbti_rejector`（curl 造 + DB 断言）
2. 终端：自我域走完 → 出口落位 → 画像页输入自述 → 类型 + 花语 + 四维 + 张力 + 职业方向渲染
3. `insufficient`：短文本输入 → 优雅降级
4. 拒绝者回声卡在触发后可见

## 5. 不做清单

- 不动 QuizGamePage（双入口并存不合并）
- 画像页不做分享出口（诗签模式已有；画像分享留后续叠加）
- 不接 psychology_analyzer（/v1/mbti 已覆盖）
- MBTI 结果不落档（留页不留库）
- 母舰不加画像常驻入口（重访走自我域出口；聚合入口后续统一改进）

---

## 修订记录

### v0.2 · 2026-11-20 · 交付实录

**交付物**：
- 后端 looma `29f784e`：make_choice 补 choice_label（step3/step7）；act1_make_choice 传 label 入 engine history + detect_strategies 去重落库 + metadata 审计；新增 `GET /v1/narrative/engine/emergent-strategies`（optional_auth）
- 终端 PlanetX `82597ca`：解锁自我域；出口「走进你的 T 空间」→ TSquarePortraitPage（拒绝者回声卡 / 自述 TextArea ≥20 字门槛 / 三态诚实降级 / 张力卡 / 职业方向 / 留页不留档页脚）；MbtiApi + types/mbti 对齐 tatha 三态契约；sp_* 双语 32 键

**实施中发现的第二处空检测根因**（方案 v0.1 只预见了第一处）：
- 第一处（方案已预见）：act1 把 imprint_name 记入 engine history，拒绝者关键词匹配的是 choice label——已修（label 透传）
- 第二处（实施中发现）：`detect_strategies` 读 `get_history("latest")`，而 `record_choice` 按真实 session_id 存——key 恒不匹配，**五类涌现策略检测全部空转**。修法：detect_strategies 改按 `_user_histories[user_id]` 聚合该用户全部会话历史（拒绝 ≥2 次本就跨会话累积）；record_choice 补记 user↔session 映射与 visited_domains（act1 流程不经过 record_domain_enter）

**验收实录**（模拟器 Mate 60 RS，截图存档 `.deveco/verify/slice3-t-portrait/` 40 张）：
1. 空检测修复：curl 走两次自我域选「拒绝。这不是我。」→ `emergent_strategy_log` 出现 `mbti_rejector`（去重后仅 1 行）✅
2. 终端走域 35.1s completed 落库 → 出口「走进你的 T 空间」落位 ✅
3. 三态：ok（ESTJ 100% 菊花 + 四维双色条 + 张力 + 职业方向）/ partial（ESTX + 未定轴 J/P + 不附花语职业）/ insufficient（「T 空间还没有照出你的形状」）✅
4. 拒绝者回声卡触发后可见（「镜子记住了」置顶）✅
5. 前端门槛：「太短」输入 → 至少 20 字提示，不发起请求 ✅

**遗留**：tatha 8010 进程（`PYTHONPATH=src uvicorn tatha.api.app:app --port 8010`，日志 /tmp/tatha_8010.log）仍在运行——网关 /v1/mbti 依赖它，去留由用户定。

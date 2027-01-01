# 六域终端化规划（106 解封判定线）

> **版本：** 1.4 · **日期：** 2026-11-20
> **状态：** 切片 0–5 全部落地验收（2026-11-20）——106 解封判定线达成，解封动作待用户裁定
> **关联：** [PLANETX_CAREER_DOMAIN_TRIAL_PILOT.md](./PLANETX_CAREER_DOMAIN_TRIAL_PILOT.md) · [PHILOSOPHY_AUDIT_2026-11-19.md](./PHILOSOPHY_AUDIT_2026-11-19.md) · [COWORKER_ATTESTATION_DESIGN.md](./COWORKER_ATTESTATION_DESIGN.md) · [TRUST_LAYER.md](./TRUST_LAYER.md) · [SELF_DOMAIN_SLICE3_PORTRAIT_PLAN.md](./SELF_DOMAIN_SLICE3_PORTRAIT_PLAN.md) · [TRUST_DOMAIN_SLICE4_GRAPH_REVISION.md](./TRUST_DOMAIN_SLICE4_GRAPH_REVISION.md)

---

## 0. 裁定

- **六域走终端（Harmony App）。** web PlanetX（5173）只保留对照验证，不再是叙事主战场。
- **六域终端走通 = 106 解封判定线。** 终端机业务逻辑完成的标志性工程就是它。
- **逐域垂直切片，不等六域对照表**（沿用试点纪律）。每域自己走完再给自己的出口。
- **B1（成长记录面）不再是独立前置项**：并入身份域切片交付——域完成事件需要落点，天然带动最小成长记录面。

## 1. 现状盘点（2026-11-19 代码证据）

| 层 | 状态 | 证据 |
|----|------|------|
| 引擎 `domain_engine.py` | ✅ 六域全定义、6×6 交互矩阵、四类回声、五种涌现策略检测 | `src/agents/domain_engine.py`（647 行） |
| 叙事内容 `narrative_content.py` | ✅ 六域均有 icon/color/emotion_arc/encounter/choices/convergence | `src/agents/narrative_content.py`（657 行） |
| 路由 `narrative_routes.py` | ✅ `VALID_DOMAINS` 接受全部六域；start/event/end/feedback | host:5200 `app.py:324`，前缀 `/v1/narrative` |
| 网关链路 | ✅ 理论通——未迁移 looma 蓝图由 fallback 兜到 ：5200，完整 path+query、Authorization 透传 | zervi `api-gateway/src/main.rs:107`；**需 e2e 实测确认**（§6 待办 1） |
| 终端 API 封装 | ✅ 镜像已备：`narrativeApi.ets` + `apiRoutes.ets` NARRATIVE_* 常量 | PlanetX-harmony `shared-core-mirror/` |
| 终端页面 | ❌ 零页面。母舰三入口（星海答题/舰队/星域匹配）无六域之门 | `GamePage.ets` |
| 前端走通 | ❌ 仅 web 职业域（含诗域回声三拍）；SaaS 试用出口仅接受 `职业域` | 试点文档 |

## 2. 终端架构决策

1. **通用域叙事组件，不是六个页面。** 六域共享 encounter/choices/convergence 结构，`DOMAIN_CONTENT` 已带 icon/color——做一个 `NarrativeDomainPage`（按 `domain` 参数驱动、域主题着色），六个域只是六份配置。维护成本 1/N，新增域改配置不改代码。
2. **母舰入口升级：** 「星海答题」入口升级为**六域之门**——六枚域门（含锁定态：未开放的域显示迷雾遮罩而非隐藏），对应路由进 `NarrativeDomainPage`。
3. **叙事面与业务面分离：** 职业域叙事（六域之门内）与星途 Tab（JD 对标业务面）是两个面，互不吞并。叙事走完的出口负责把用户引向业务面。
4. **出口按域设计，不是每域都给 SaaS 试用**（试点里职业域出口是 T-space 定价页，这条在终端职业域沿用；其余域见 §4）。

## 3. 扩展纪律（对齐试点文档「扩展三处」，终端版）

每域切片走通 = 改同样的**三处**：

1. **完成条件**：六域之门该域解锁 + `narrative_routes` 域名单确认（引擎已全接受，终端只管门名单）；
2. **出口**：该域出口目标按 §4 表落位，出口参数带 `domain`（刚走完的域）与 `campaign`（同一张裂变码）；
3. **事件**：`/v1/narrative/start|event|end` 的 `domain` 用刚走完的那一域；出口触发的事件（`trial_clicked` 等价物）同域同裂变码。

**不做清单**（沿用试点 + 终端新增红线）：

- 不把星际等级当试用资格，不按等级改价，不改经验公式；
- 不把传播人数换成档位判定；传播计数只在被邀请人完成人格测试时增加；
- **叙事分数 ≠ 真实信任资产**：域内「信任」是叙事机制，绝不写入、映射或暗示真实 `trust_attestations`（信任域切片另有出口规则，见 §4）；
- 试点文档的问询引擎域名单警告继续有效：引擎里「学习/生活/社交/健康/创意」那组不要写进 `domain`。

## 4. 切片排序与验收

| 切片 | 域 | 出口 | 底座/依赖 | 验收 |
|------|----|------|----------|------|
| **0** | 组件 + 职业域移植 | 沿用试点：T-space 定价页（带 `region/domain/campaign`） | `narrativeApi.ets` 已备；网关 fallback 实测 | 母舰 → 六域之门 → 职业域叙事走完（含诗域回声三拍）→ 出口可点 → `/v1/narrative` 事件落库（host:5200 SQLite 可查） |
| **1** | 诗域 | **诗签分享**——完成页生成诗签（域主题色 + 诗选内容），经 share/裂变分享 | `poetry_search.py` + share_code + 裂变码 | 诗域走完（涌现策略「诗域避难所」检测就位）→ 诗签可分享 → 分享带 campaign 归因 |
| **2** | 身份域 | **完善星际档案**——出口引到档案补录（timeline 补录面） | **本切片交付 B1：最小成长记录面**（timeline 四类事件消费 UI） | 身份域走完 → 出口落到成长记录面 → `project_record` 等事件可记录、可回看 |
| **3** | 自我域 | **T 空间画像**——叙事化 MBTI 结果页 | `mbti_analyzer` / `psychology_analyzer`；与 QuizGamePage 表单版双入口并存 | 自我域走完 → 画像页可见类型与张力 → 「MBTI 拒绝者」隐藏路径可触发（拒绝 ≥2 次标签） |
| **4** | 信任域 | **裂变网络看板**——六度分隔诚实可视化（真实核销边 BFS ≤3 度 + 漏斗 + hub + 口径卡），出口按钮「看看你的真实网络」→ `TrustGraphPage`（**v1.1 改版**，方案见 TRUST_DOMAIN_SLICE4_GRAPH_REVISION.md） | **零表结构改动**：`invite_redemptions ⋈ invite_codes` 即边表；后端新增 `GET /v1/referral/graph`；佐证边留 P1 叠加同图 | 信任域走完（「信任刷分」检测就位）→ 出口不出现任何叙事分数，只出现真实核销数据（度/漏斗/每边可核验） |
| **5** | 迷雾域 | **无出口**——叙事已写死「但迷雾没有出口」（`narrative_content.py:395`），这是设计不是缺失 | 无新底座；矩阵红线迷雾→信任 FORBIDDEN 已定 | 迷雾域可独立走通（「迷雾速通」策略成立）→ 走完无出口、无试用、无分享——只有叙事本身 |

排序理由：诗域增量最小（三拍已在职业域切片验证）；身份域承接 B1；自我域是测评叙事化升级；信任域原压后等佐证，v1.1 改版后以裂变网络看板出口先行（真实数据现成，佐证边 P1 叠加同图，不必等待佐证 P0）；迷雾域是终局彩蛋。切片 4 提前于切片 3 执行（2026-11-20 落地）。

## 5. 106 解封判定线

以下全部达成即视为终端机业务逻辑完成，106 可解封：

1. 切片 0–5 全部验收通过（六域在终端全部可走）；
2. 每域 `/v1/narrative` 事件全链路落库（终端 → 网关 → host:5200）；
3. 各域出口按 §4 设计触发，`campaign` 归因不丢；
4. 解封**不要求**：共事佐证 P0 完成（只影响切片 4 出口形态）、六域对照表（仍是之后的设计验证）、web 端五域（对照用途）。

## 6. 风险与待办

1. **网关 fallback 实测**（切片 0 第一步）：`/v1/narrative/*` POST 经 api-gateway 兜到 ：5200 属注释语义，未实测过终端全链路，须先用 curl/联调构建打通再铺 UI；
2. **涌现策略内容支撑**：检测规则已在引擎里（诗域避难所/信任刷分/迷雾速通/MBTI 拒绝者/跨域黑客），但各域上线时须确认触发路径有真实叙事内容接住，不做成空检测；
3. **切片 4 佐证叠加**：出口已改为裂变网络看板（v1.1）；共事佐证 P0 落地后佐证边叠加进同一张图（P1），原「佐证计数上看板」意图不丢失；
4. **职业域出口跨端跳转**：终端内 H5 打开定价页的体验需在切片 0 实测（token 不进 URL，沿用试点归因纪律）。

---

## 修订记录

| 版本 | 日期 | 说明 |
|------|------|------|
| 1.1 | 2026-11-20 | 切片 4 出口改版：佐证预览 → 裂变网络看板（六度分隔诚实可视化，`GET /v1/referral/graph` + TrustGraphPage）；佐证边降为 P1 叠加项；切片 4 提前于切片 3 落地；星途母舰增「星际档案 + 裂变网络」常驻入口 |
| 1.2 | 2026-11-20 | 切片 3 落地（方案见 SELF_DOMAIN_SLICE3_PORTRAIT_PLAN.md）：自我域出口「走进你的 T 空间」→ TSquarePortraitPage（三态诚实降级 + 拒绝者回声卡 + 留页不留档）；后端修复涌现策略空转双根因（act1 传 imprint_name 而非 choice label + detect_strategies 读 "latest" history 恒空）；新增 `GET /v1/narrative/engine/emergent-strategies`；「MBTI 拒绝者」隐藏路径从终端可触发（两次拒绝 → mbti_rejector 落库）|
| 1.3 | 2026-11-20 | **迷雾双轨决策**：act1 迷雾域保持原生域地位（玩家自选、无出口是设计、FORBIDDEN 迷雾→信任、速通检测），分类/对话层的迷雾降为**认知态**（入态：置信度 <0.4 且无决策重量；出态：下轮或 24h 重判、连续两次不明降级普通兜底），记独立 `epistemic_status` 永不改写 `active_domain`；红线：分类失败永不路由进迷雾域叙事走廊。切片 5 不受影响，照原案交付 |
| 1.4 | 2026-11-20 | **切片 5 落地（六域收口）**：解锁迷雾域，done 页迷雾回声（「但迷雾没有出口。你走过的，就是它给你的全部。」）替代出口按钮——无出口、无试用、无分享，只有叙事本身；保留重走与返回六域之门。验收：新账号单走迷雾 → completed + `unknown_speedrun` 落库 ✅；模拟器走域 54.2s completed 落库、完成页无任何出口按钮 ✅（截图 `.deveco/verify/slice5-mist-domain/` 13 张，终端 `283bec5`）。**切片 0–5 全部验收通过，§5 解封判定线达成** |
| 1.0 | 2026-11-19 | 定稿：六域走终端（106 解封判定线）；通用域叙事组件 + 母舰六域之门；六切片排序与验收；扩展三处终端版纪律；B1 并入身份域切片 |

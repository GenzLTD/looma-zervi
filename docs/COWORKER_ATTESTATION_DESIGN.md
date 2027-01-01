# 共事佐证 Attestation：裂变交集 → 职业履历可信度

> **版本：** 0.1（设计草稿） · **日期：** 2026-11-19
> **状态：** 待裁定 → 待排期
> **机器可读：** 待补 `cowork.v1.json`（本文定稿后从 trust.v1.json 派生）
> **关联：** [TRUST_LAYER.md](./TRUST_LAYER.md) · [TIMELINE_EVENT_MODEL.md](./TIMELINE_EVENT_MODEL.md) · [SOCIAL_GRAPH_GUIDE.md](./SOCIAL_GRAPH_GUIDE.md) · `trust.v1.json` · `timeline.v1.json`

---

## 0. 核心命题（Jason 推演，2026-11-19）

邀请码在真实生活中不会胡乱派发——**只对有真实交集的群体传播才有效**。由此推演：

- 裂变机制的有效传播面 = 与用户有人际交集的群体；
- 求职侧「职业履历验证」的可信度来源 = 与用户有职业交集的群体（前同事、同行）；
- **这两个群体高度重合。** 会接受你邀请码的人，恰好就是能证明「我 2023–2024 与他在 X 公司共事」的人。

**结论：裂变图与信任图同源。** 社交裂变沉淀下来的关系边，就是职业履历佐证的证人网络——一张网，两笔资产（增长资产 + 信任资产）。

```text
邀请码传播（有交集才有效）
        ↓ 沉淀
社交关系边（invite / fleet / enterprise 共属）
        ↓ 其中职业交集部分
共事窗口交叠（同企业 + 时间窗重叠）
        ↓ 双边确认
共事佐证 Endorsement（背书卡）
        ↓ Trust Agent 聚合
履历可信度 Attestation → 求职面消费（简历可信度 / 深度匹配加权）
```

**一句话：** 别人平台用「好友数」冒充信任；我们把裂变沉淀的真实交集，铸成可验证的「共事事实」。

### 0.1 产品定位前提（2026-11-19 Jason 裁定）

终端机是**职业成长伴侣**（带陪伴性质），**不是招聘求职 App**。核心价值主张：**长期陪伴，记录成长历程，增值自我价值——不以求职成功为终点**。由此确定本设计在产品中的位置：

- **核心用户**：大学生与职业初期迷茫者。正常职场人不常跳槽——「换工作」是低频职业节点，不是日常；
- **JD 的角色**：JD 是**成长对标尺**（找短板的参照物），不是申请目标；
- **主体性原则（没有企业主体）**：业务逻辑中只有**自然人**主体——合伙人（schema 中 share_targets 的 `career_partner` 切片即此语义）。没有 HR 主体、没有企业资格审核、不沿袭传统招聘 App 的主体划分。HR 也是自然人，只是某段时期在 HR 岗位而已；企业只是共事的**场景标签**，仅在 QCC 信用查询中作为背景信息呈现。验证的对象永远是自然人。**没有百年不倒的企业，只有顽强成长的个体**——资产与信任的唯一主体，是个体的成长历程；
- **陪伴态（默认态，隐私开关关闭）**：日常循环 = 对着意向 JD 持续找技能/项目短板 → 记录收获与成长经历。timeline 的 `project_record` / `learning_activity` / `check_in` / `mission_completed` 正是为此设计——**这是 App 的心跳**；
- **证明态（隐私开关打开的时刻）**：任何需要出示或验证的时刻——求职、晋升、评审、合作都只是**场景之一**，不是叙事中心，更不是终点；
- **第一观众原则**：成长记录与佐证凭证的第一观众是**用户自己**——复盘、回顾、自我叙事。对外出示永远排在自我价值之后；
- **隐私开关是双态总闸**：默认关闭，大多数时间关闭。

**因此共事佐证不是日常功能，更不是求职工具——它是成长历程的「事实锚点」**：让用户回看的每一段成长叙事都有同行者见证、有可验证的事实支撑。它的证据在陪伴态中自然累积（成长记录 + 共同经历），开关打开的那一刻才需要被铸造和出示。日常产品重心永远是成长循环闭环，本设计只负责「节点时刻」的兑现。

---

## 1. 与现有信任模型的边界

### 1.1 现状的三个约束（决定本设计的形态）

| 约束 | 现状 | 设计含义 |
|------|------|----------|
| `trust_attestations` 表 `UNIQUE(candidate_id, claim_type)` | 每候选人每 claim_type 仅一张卡 | 共事佐证天然 **1:N**（多段经历、多个背书人），不能直接塞进 attestation 表 → 需要**明细层 + 汇总层**两級结构（§3.2） |
| `enterprise_users` 只有 `(enterprise_id, user_id, role)` | 共属关系**无时间区间** | 窗口交叠不能只靠共属边 → 需要新增 timeline `employment` 事件作为时间窗真源（§3.1） |
| timeline `event_kind` 无就职类事件 | phase1 仅 quiz/resume_ingest/check_in 等 | `employment` 作为 phase1 扩展 kind 新增 |

### 1.2 双边性：与现有 attestation 的本质差异

现有四类 claim（identity / collaboration / communication / influence）都是 **Trust Agent 从候选人自己的记忆流里单边推导**。共事佐证是**双边行为**：

- 证据分布在**两个人**的数据里（各自的 employment 窗口）；
- 确认动作需要**双方**参与（候选人授权 + 背书人确认）；
- 因此明细层必须独立建表，attestation 只做汇总投影。

### 1.3 红线（继承 TRUST_LAYER.md §1，不重复竞品路线）

- **链接 ≠ 信任**：仅存在邀请边/好友边**不能**产生任何 verified 佐证；
- **几何层只作发现机制**：social 图（六度/共属边）只用来**推荐候选背书人**，不产生信任本身；
- **不是 LinkedIn 式 Endorse**：不是「点一下技能 +1」，而是一次**有证据链的共识交换**（同构于 `consensus_exchange`）；
- **企业不是信任主体**：`enterprise_id` / `company_name` 只是共事场景标签，任何流程不得引入企业资质审核、企业账号体系或 HR 专属界面。

---

## 2. 概念模型

```text
employment window（本体）      —— 每用户自己的就职窗口：公司 + 起止时间
        ↓ 两人同企业 + 窗口交叠 ≥ 阈值
overlap（几何事实）            —— 系统可计算，无需人参与
        ↓ 候选人发起授权 + 背书人显式确认（双边共识）
cowork_endorsement（明细背书） —— 一段共事事实的证人确认，Ed25519 签名
        ↓ Trust Agent 聚合（多条明细 → 规则评分）
cowork attestation（汇总凭证）—— 每候选人一张，claim_type='cowork'
        ↓
求职面消费                     —— 简历可信度标注 / 深度匹配加权 / 企业侧 verify
```

| 层 | 回答的问题 | 强度 |
|----|-----------|------|
| overlap | 两人结构上是否同企业同窗口共事过？ | 弱（几何层） |
| endorsement | 证人是否显式确认了这段共事？ | 强（记忆层+动作） |
| attestation | 多个证人、多段经历是否足以支撑「履历可信」？ | 强（凭证层） |

**证人网络的扩展**：核心用户是大学生/职业初期，多数人没有丰富的前同事资源。证人不限于前同事——对核心用户，**fleet 学伴与项目队友是主要证人**（graph 的 `fleet_members` 共属边 + timeline 预留的 `fleet_co_presence` 事件正是这个位置）。P0 只做 `employment` 窗口（有工作经历的用户先受益）；`fleet_co_presence` / `project_record` 共处窗口留待后续期扩展，本体位置已预留。

---

## 3. 数据模型

### 3.1 timeline 新增 `employment` 事件（时间窗真源）

复用 `timeline_events` 表，新增 event_kind（`timeline.v1.json` enums 追加进 `phase1_required`）：

```json
{
  "event_kind": "employment",
  "title": "后端工程师 · 某公司",
  "occurred_at": "入职日 ISO",
  "payload": {
    "company_name": "某科技有限公司",
    "company_normalized": "某科技有限公司",   // 去括号/空格归一，用于同名匹配
    "title": "后端工程师",
    "started_at": "2023-03-01",
    "ended_at": "2024-06-30",               // ongoing 传 null
    "source": "self_report"                  // self_report | resume_ingest | enterprise_join
  },
  "signal_quality": "self_report",           // resume_ingest 来源自动落 observed
  "confidence": 0.5,                          // self_report 默认压低；佐证成立后不回写（见 §5.4）
  "visibility": "private"                    // 默认私有，背书流程中按需放行
}
```

**写入路径：**
1. `resume_ingest` 桥接：简历解析出的任职经历自动投影为 N 条 `employment` 事件（source=`resume_ingest`）——**这是冷启动主力**，求职用户上传简历后即有窗口；
2. 手动补录：ProfilePage / 母舰档案卡入口（source=`self_report`）；
3. enterprise 加入事件（source=`enterprise_join`，未来企业实名后可信度最高）。

**幂等键：** `(user_id, source_system, source_ref, event_kind)`，同段经历重复解析只更新不重插。

### 3.2 新表 `cowork_endorsements`（明细背书层）

```sql
CREATE TABLE IF NOT EXISTS cowork_endorsements (
    id                  TEXT PRIMARY KEY,          -- cwe_{uuid_short}
    candidate_id        TEXT NOT NULL,             -- 被佐证人
    endorser_id         TEXT NOT NULL,             -- 背书人
    enterprise_id       TEXT DEFAULT NULL,         -- 共属边命中时的场景提示（非主体引用，可空：纯同名匹配）
    company_name        TEXT NOT NULL,             -- 归一后公司名（经历标签，非企业主体）
    window_start        TEXT NOT NULL,             -- 交叠窗口起（ISO 日期）
    window_end          TEXT DEFAULT NULL,         -- 交叠窗口止；null = ongoing
    overlap_months      INTEGER NOT NULL,          -- 交叠月数（硬门槛校验用）
    status              TEXT NOT NULL DEFAULT 'pending',
                        -- pending | confirmed | declined | revoked | expired
    request_message     TEXT DEFAULT '',           -- 候选人附言（可选）
    candidate_consent_at TEXT DEFAULT NULL,        -- 候选人发起授权时间
    confirmed_at        TEXT DEFAULT NULL,         -- 背书人确认时间
    expires_at          TEXT DEFAULT NULL,         -- pending 过期时间（发起后 14 天）
    signature           TEXT DEFAULT '',           -- Ed25519 looma_sig_v1:...（confirmed 时签）
    evidence_refs       TEXT DEFAULT '[]',         -- JSON：双方 employment 事件 id + 确认记忆体 id
    created_at          TEXT DEFAULT (datetime('now')),
    updated_at          TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (candidate_id) REFERENCES users(id),
    FOREIGN KEY (endorser_id) REFERENCES users(id),
    UNIQUE(candidate_id, endorser_id, company_name, window_start)  -- 同证人对同段经历仅一条有效
);
```

**状态机：**

```text
pending ──confirm──→ confirmed ──revoke(任一方)──→ revoked
   │                                          （revoked 不删除，保留审计链）
   ├──decline──→ declined
   └──14 天未响应──→ expired
```

**索引：** `(candidate_id, status)`、`(endorser_id, status)`、`(candidate_id, company_name)`。

### 3.3 汇总层：`trust_attestations` 扩展 claim_type

- `trust.v1.json` 的 claim_type enum 追加 **`cowork`**；
- Trust Agent 聚合 confirmed 明细 → upsert 一张 `claim_type='cowork'` 汇总卡（`UNIQUE(candidate_id, claim_type)` 天然适配：明细多行、汇总一行）；
- `claim_statement` 例：「职业履历中 N 段经历获 M 位前同事共事佐证（覆盖 20XX–20XX）」；
- `evidence_refs` 指向 cowork_endorsements.id 列表；
- `evidence_type='cowork_consensus'`。

---

## 4. 背书流程（短暂交集 → 记忆体 → 凭证）

### 4.1 时序

```text
候选人                          系统                          背书人
  │                              │                              │
  │ ① 发起「佐证我的履历」        │                              │
  │────── POST /cowork/requests ─→│                              │
  │                              │ ② 图上找同企业边 +            │
  │                              │    双方 employment 窗口交叠    │
  │                              │ ③ 返回候选背书人列表           │
  │ ④ 勾选 + 附言                 │                              │
  │────── POST /cowork/requests ─→│ ⑤ 建 pending 明细（14 天过期）│
  │                              │────── push/站内信 ──────────→ │
  │                              │   「你们于 2023-03~2024-06    │
  │                              │    同在 {公司}，确认共事？」   │
  │                              │   （背书人只见窗口+公司名，    │
  │                              │    不见完整履历 §7）           │
  │                              │ ⑥ 显式确认                    │
  │                              │←──── POST /cowork/confirm ───│
  │                              │ ⑦ 写 cowork_confirmation      │
  │                              │    trust_memory（共识交换）    │
  │                              │ ⑧ Ed25519 签名明细卡          │
  │                              │ ⑨ Trust Agent 重算汇总卡      │
  │←────── 通知「佐证已生效」 ────│                              │
```

### 4.2 窗口交叠判定（几何事实，纯计算）

```
overlap_start = max(A.started_at, B.started_at)
overlap_end   = min(A.ended_at ?? today, B.ended_at ?? today)
overlap_months = (overlap_end - overlap_start) / 30.44
有效当且仅当 overlap_months >= 3        # 硬门槛：防「擦肩而过」式佐证
```

- 匹配优先级：`enterprise_id` 相等 > `company_normalized` 相等（不同企业名册但同名，允许但降权）；
- 双方都没有 employment 事件时：仅 enterprise 共属边 → 只出 **weak 候选**，提示双方补时间窗（不产生任何 confirmed，红线：共属边单独不足以佐证）。

### 4.3 防擦边规则

- 交叠 < 3 个月：不出候选；
- 背书人本人该段无 employment 事件：不出候选（证人自己得先有这段经历）；
- 窗口来源**双方均为 self_report**：可确认，但 confidence 封顶 0.5（§5.2）。

---

## 5. 防合谋与置信度

### 5.1 硬约束（不满足直接拒绝）

| 约束 | 目的 |
|------|------|
| 窗口交叠 ≥ 3 个月 | 消灭「加好友即背书」 |
| 背书人该段经历必须有 employment 事件 | 证人的证词先自证 |
| 同 (candidate, endorser, company, window) 唯一 | 防重复刷同一段 |
| pending 14 天过期 | 防僵尸请求占位 |

### 5.2 软权重（进 confidence_score，内部用不外显）

```
段置信 = base
       + 0.2 × (任一方窗口来源为 resume_ingest / enterprise_join)   # 交叉来源加成
       − 0.2 × (双方均 self_report)                                  # 自说自话封顶
       − 0.1 × (无 enterprise_id，仅同名匹配)
汇总置信 = f(段数多样性, 证人独立性, 时间衰减)
       · 多样性：不同公司/不同时间段的佐证非线性累加，3 段近似饱和（防堆量）
       · 独立性：A↔B 互背 + 邀请边闭环 → 两段只按 1 段计（互刷检测）
       · 衰减：confirmed_at 距今每满 2 年 −0.1，衰减到底即卡过期重申
```

### 5.3 信任不能买、传播数不算分

- spread_count / 邀请数**不进任何置信度公式**（红线：链接 ≠ 信任）；
- 背书人自身档案状态（identity 卡 verified 与否）作为权重输入——**账号本身的可信度是背书的先验**。

### 5.4 不回写自评

佐证成立后**不回写**候选人 employment 事件的 confidence——履历本体保持 append-mostly 与信号纯度；可信度只存在于凭证层（与 TIMELINE_EVENT_MODEL「派生视图不污染本体」一致）。

---

## 6. API 端点（挂在 trust_bp 下）

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/v1/trust/cowork/requests` | 候选人发起：body `{ company_window: {...}, endorser_ids: [...] }`；返回可成交集与不可达原因 |
| GET  | `/v1/trust/cowork/candidates?window=...` | 列出某段经历的候选背书人（图 + 交叠计算） |
| GET  | `/v1/trust/cowork/requests?role=endorser` | 背书人收件箱（pending 列表） |
| POST | `/v1/trust/cowork/confirm` | 背书人确认 `{ request_id }` |
| POST | `/v1/trust/cowork/decline`  | 背书人拒绝 |
| POST | `/v1/trust/cowork/revoke`   | 任一方撤销 confirmed（audit 留痕） |
| GET  | `/v1/trust/cowork/summary`  | 本人视角：明细 + 汇总卡 |

**复用：** 签名/验证走 `sign_attestation` / `verify_attestation`；对外分享复用 share_code + audit-log（第三方 verify 时 cowork 明细进 attestation payload）。

---

## 7. 隐私红线

0. **隐私开关是总闸（双态门控）**：开关关闭（陪伴态）时，对外出示与第三方 verify 全链路不可用；佐证的**积累**（候选人主动发起、背书人确认）属于个人资产沉淀，陪伴态下允许静默进行、但不做任何推送打扰。开关打开（证明态）时，凭证层按 consent_scope 放行；
1. **背书人只看窗口，不看履历**：确认页仅呈现「共事窗口 + 公司名」，绝不透出候选人完整 employment 列表；
2. **候选人履历默认 private**：employment 事件 visibility 默认 `private`（timeline 已有 private/l1/l2/l3 分级），背书流程中仅按最小必要放行交叠段落；
3. **不反向暴露**：候选人发起请求不暴露「系统认为你认识谁」——候选背书人列表只对发起人本人可见，且 enterprise 共属边命中才展示；
4. **撤销留痕**：revoked 不物理删除（审计链），但从一切对外呈现中摘除；
5. **audit_log 扩展**：背书确认/撤销/verify 均入 `/v1/trust/audit-log`。

---

## 8. 消费点：双态下的位置（方案落地的「为什么」）

### 8.1 陪伴态（默认态，日常循环——App 的心跳）

日常循环与共事佐证**解耦**：JD 对标 → 短板发现 → 成长记录（project_record / learning_activity / check_in）→ 复盘曲线。此态下佐证引擎**静默沉淀**候选（图边 + 窗口交叠在后台可计算），不出现在任何界面上、不推送。陪伴态的体验纯度优先。

### 8.2 出示时刻（隐私开关打开——场景位，非终点位）

- **用户自己先看**：里程碑回顾——「这段成长被 N 位同行者见证过」。凭证首先是自我叙事的事实锚点，其次才是对外出示的素材；
- **简历卡标注**：ResumePage 标「N/M 段经历有共事佐证」；
- **深度匹配**：jd-deep-match 可携带 `cowork_verified_count` 作为履历真实性先验；
- **第三方验证（P1）**：收到 share_code 的**自然人**可独立验证 Ed25519 签名——对方可能恰好是 HR 从业者、猎头或潜在合伙人，但均以自然人身份查看（`career_partner` 切片语义）。**没有企业账号、没有企业资质审核、没有 HR 专属界面**；
- **关键**：记录得越久，**自我资产越厚**。资产属于用户自己，不为任何单一场景而积累——求职只是它顺带能兑换的场景之一，复盘与自我认知才是每天的回报。

### 8.3 母舰面（信任资产的呈现位）

- 星际档案卡新增一行：「共事佐证 N 段」——与 XP/人格并列的成长轴（信任成长轴）；
- 裂变闭环：邀请同企业同事加入 → 邀请边 + enterprise 共属边同时成立 → 佐证候选自动解锁——**一次裂变，两笔资产入账**。

---

## 9. 分期

| 期 | 内容 | 验收 |
|----|------|------|
| **P0（后端闭环）** | `employment` kind + resume_ingest 桥接投影；`cowork_endorsements` 表；requests/confirm/decline/revoke/summary API；Trust Agent v0 规则聚合 `cowork` 汇总卡；防合谋硬约束 | curl 全流程：两测试账号同窗共事 → pending → confirm → 汇总卡 verified；交叠<3 月被拒；互刷只计 1 段 |
| **P1（双端呈现）** | 鸿蒙 ResumePage/母舰档案卡呈现；JdMatchPage 深度匹配携带佐证计数；share_code verify 含 cowork 明细 | 模拟器 UI 走查 + verify 链路端到端 |
| **P2（智能体化）** | Trust Agent v1 读双方记忆流做矛盾检测（窗口与行为时序矛盾 → contradicted）；置信度连续化 | pytest 回归 |

---

## 10. 待裁定问题（Open Questions）

1. **claim_type 命名**：`cowork` vs `experience` vs `career_verified`——影响 trust.v1.json 枚举，一次定稿；
2. **同名企业匹配**是否放开（无 enterprise_id 时）：本稿允许但降权 0.1，若风险厌恶可 P0 先关；
3. **背书人是否需要付费/荣誉激励**：本稿立场是**不激励**（激励即合谋动机），佐证是双方共同资产的自然动作；
4. **过期重申**：confirmed 卡 2 年衰减到底后是自动 expired 还是提示重申，涉及凭证生命周期语义；
5. **P0 优先级裁定**：按 §0.1 定位，陪伴态的**成长循环闭环**（JD 对标 → 短板追踪 → 成长记录 → 复盘）才是 App 心跳、是终端机业务逻辑补全的主线；共事佐证 P0 是否让位、排到成长循环之后——**待 Jason 裁定**。

---

## 修订记录

| 版本 | 日期 | 说明 |
|------|------|------|
| 0.1 | 2026-11-19 | 初稿：裂变交集与履历佐证同源命题；明细/汇总双层模型；防合谋与隐私红线 |
| 0.2 | 2026-11-19 | 按成长伴侣定位重构：§0.1 双态模型（陪伴态/证明态）+ 隐私开关总闸；证人网络扩展至 fleet 学伴/项目队友；§8 消费点按双态重排 |
| 0.3 | 2026-11-19 | 澄清产品哲学：不是招聘求职 App，不以求职成功为终点。新增第一观众原则（用户自己是第一观众）；JD 定位为成长对标尺而非申请目标；§8.2 从「兑现位」改为「场景位，非终点位」——凭证首先是自我叙事的事实锚点 |
| 0.4 | 2026-11-19 | 主体性原则定稿：业务逻辑中只有自然人主体（合伙人），没有 HR 主体、没有企业资格审核。企业降格为场景标签（仅 QCC 背景信息）；验证对象永远是自然人。「没有百年不倒的企业，只有顽强成长的个体」 |

# 成长画像相关 PR 评审清单（G-P4）

> 适用范围：所有涉及 `timeline_events` / `derived_profiles` / `growth` API / DemoPeter Cursor 导入链的 PR。
> 用法：作者填「自核」列，非作者 review 与独立成员隐私签字各填一列；任一项未通过则该签字不生效。

## 1. 六项硬核对

| # | 核对项 | 通过判据 |
|---|---|---|
| 1 | 无原文外带 | payload 只含计数/元数据键，无对话原文、title、summary、`resume_fulltext` |
| 2 | 不推断动机 | `motivation` 固定 `not_inferred`；无表情/语音/生物/行踪推断 |
| 3 | PII 禁写键有效 | `sanitize_payload` 剥离 email / phone / id_card / token 等；新增字段同步受限 |
| 4 | 用户可撤回 | `/export` 可导出，`/me?confirm=yes` 可软删，`superseded_by` 修正链可用 |
| 5 | 默认关门控 | `EXTERNAL_SIGNAL_ENABLED=false` 默认；手动事件不接受 `external_signal` |
| 6 | 证据来源标注 | PR 描述区分本机 / Mac / HUAWEI / 合成 fixture；三批证据不拼凑 |

## 2. 流程要求

- 每个工作包一个 feature branch：`feat/growth-{包号}-{简述}`。
- 至少 **1 名非作者成员** review 通过；作者不得自审自签。
- 至少 **1 名未参与 PR 的成员** 提交隐私签字，逐项核对上述六项；签字只代表隐私边界通过，不代表批准合并。
- owner 消解阻断须在 PR 留说明，不静默代签、不静默合并。
- PR 描述必须含：改了什么、验证了什么、测试输出、未做项、数据来源。
- Mac / HUAWEI 负责本地构建与真实语料端到端复验；Dell 负责代码/契约/合成样本验证。

## 3. 签字模板

```text
## 隐私签字 · <成员名> · <日期>
核对对象：<repo>#<PR> @ <head sha>
1. 无原文外带：通过 / 未通过（说明）
2. 不推断动机：通过 / 未通过（说明）
3. PII 禁写键：通过 / 未通过（说明）
4. 用户可撤回：通过 / 未通过（说明）
5. 默认关门控：通过 / 未通过（说明）
6. 证据来源标注：通过 / 未通过（说明）
结论：隐私边界 6/6 通过 / 未通过。仅代表隐私边界，不代表批准合并。
```

## 4. 风险红线

- 禁止把画像用于自动决定录用、淘汰、权限。
- 禁止把一次性测评结果当结论；只能写 `initial_hypothesis` 并按活跃月衰减。
- 数据稀疏时返回 `confidence=low`，禁止编造精确画像或伪精确图表。
- 测试全绿不等于语义正确：必须核对 `events_written` / `event_count` / `evidence_refs` 实际值。

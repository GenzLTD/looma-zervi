# 产品哲学端到端审计报告

> **日期：** 2026-11-19 · **审计人：** DevEco Code（Jason 委托）
> **范围：** 三仓端到端——PlanetX-harmony（终端）、looma-zervi（后端 host:5200 / core:5300）、zervi-rust（网关+职岗服务）
> **对照标准：** COWORKER_ATTESTATION_DESIGN.md §0.1 五条哲学锚点
> **方法：** 端点面清点 → 页面可达性（main_pages.json）→ 后端蓝图注册核查 → 红线验证 → 措辞扫描

---

## 总体判定

**红线全部成立，骨架哲学自洽；但终端措辞体系仍把自己钉在「求职 App」上，且陪伴态心跳循环在终端缺失后半段。** 后端存在一套未进终端链路的传统招聘遗留子系统（投递/HR 角色/企业主体），属于需下线或归档的技术债。

| 锚点 | 判定 |
|------|------|
| 职业成长伴侣，不以求职成功为终点 | ⚠️ 骨架符合，**措辞违背**（A1） |
| 第一观众原则（用户自己是第一观众） | ✅ 符合；一处后端遗留暴露点（A4d） |
| JD 是成长对标尺，不是申请目标 | ⚠️ 匹配面符合；残留投递按钮（A2） |
| 主体性原则（只有自然人/合伙人，无 HR/企业主体） | ⚠️ 终端基本符合（死代码除外 A3）；后端遗留 HR 语义（A4） |
| 双态模型 + 隐私开关总闸 | ❌ **总闸未建设**（B2）；陪伴态心跳缺失后半段（B1） |

---

## A. 违背项（需整改）

### A1 「求职」措辞体系 —— 定位自我否定 ⚠️ 最高优先级

App 把自己定性为求职 App 的措辞遍布全站：

| 位置 | 现值 | 证据 |
|------|------|------|
| 底部 Tab `tab_career` | **求职** | `string.json:429`、`AppTabBar.ets:15` |
| `home_title` | **求职** | HomePage 页标题 |
| `jobdt_apply` | **立即投递** | `string.json:505` |
| 注册文案 | 创建你的**求职**账号 | `string.json:853` |
| 简历空态 | 上传你的第一份简历**开始求职** | `string.json:1513` |
| 隐私政策文案 | 人格测评与**求职服务** | `string.json:453` |
| 测评引导 | 职场性格与**求职方向** | `string.json:9` |

**性质：** 不是功能问题，是叙事问题——每个新用户第一次打开 App，四个 Tab 里赫然写着「求职」。与「长期陪伴、增值自我、不以求职成功为终点」直接矛盾。
**建议：** `tab_career`→「成长」，`home_title`→「成长」或「职途」；全站措辞按成长叙事重写；隐私政策文案同步修订。

### A2 JobDetailPage「立即投递」按钮 —— 无处理器的装饰按钮

`JobDetailPage.ets:432`：`Button($r('app.string.jobdt_apply'))` **没有 onClick**，点击无任何反应。既是传统招聘语义残留，也是坏体验（用户点了没响应）。
**建议：** 移除该按钮，或改造成「加入成长对标」（把该 JD 存为对标尺）——后者才是产品要的动作。

### A3 终端死代码 HR 页面

`CandidateListPage.ets`（HR 候选人列表）、`JobManagePage.ets`（职位管理）、`PartnerDashboardPage.ets`（合伙人仪表盘）**均不在 `main_pages.json`，不可路由**——纯死代码，但携带「候选人管理/HR 后台」语义。
**建议：** 删除三个文件及其专属 string 资源；`PartnerBoardPage` 保留（见 C3）。

### A4 后端传统招聘遗留子系统 —— 线上暴露、终端未用

以下蓝图在 host:5200 **注册且可达**（`app.py:268-318`），但终端 API 面清点证实**零调用**：

| 模块 | 遗留语义 | 证据 |
|------|---------|------|
| a. `application_routes.py` | 投递流程 + hr/enterprise 角色检查：「你不是该投递的求职者或该职位的 HR」（:435） | App 端点面无 `/v1/application/*` |
| b. `enterprise_routes.py` | 企业创建自封 admin（:100-131）、HR candidate view（:10, :234） | App 端点面无 `/v1/enterprise/*` |
| c. `job_post_routes.py` | 「HR 职位发布与管理」注释；任意登录用户可发布（:69，无角色门槛） | App 仅 PartnerBoardPage 只读 GET |
| d. `enterprise_routes.py:253-271` | **Trust Bridge：把信任档案挂到 HR 候选人视图上**——信任向 HR 主体暴露，违背第一观众原则 | 信任档案不应有「HR view」这个出口 |
| e. `credit_routes.py:3` | 「HR evaluation tripod」注释 | 措辞残留 |

**性质：** 企业创建**零审核**这一点与「无企业资格审核」一致（歪打正着）；但 hr/enterprise 角色模型、「HR view」、投递流程是完整的传统招聘主体结构，留在线上会被误解为产品方向，也是攻击面。
**建议：** 下线 `application_bp`、`enterprise_bp` 蓝图注册（代码归档不删除，留演示复用）；`job_post_routes` 注释改写为合伙人语义；Trust Bridge 出口（d）**必须移除**——信任呈现只走 share_code + verify 公开验签，不存在「HR 视图」。

---

## B. 缺失项（待建设——「终端机业务逻辑完成」的主线）

### B1 陪伴态心跳循环缺失后半段 ❌ 核心缺口

产品的存在理由是「JD 对标 → 短板 → **成长记录 → 复盘**」，现状：

- ✅ 前半段在场：JdMatchPage 对标（money/ease/distance）+ suggestions 短板建议；
- ❌ 后半段**零界面**：全 App 无任何 成长记录/timeline/打卡 UI（grep `timeline|成长记录|打卡|check_in` 在 pages/ 零命中）；
- ❌ 后端 `timeline_routes.py`（`/v1/timeline/*`）已就绪且未被终端消费——`project_record` / `learning_activity` / `check_in` / `mission_completed` 四类事件有 API、无 UI。

**用户记不下成长，陪伴就不成立。** 这是双态模型里陪伴态的主体工程，建议列为 P0。

### B2 隐私开关（双态总闸）未建设 ❌

- 终端：`PrivacyStore.ets` 只是**隐私政策同意门**（政策弹窗），不是产品级隐私开关；
- 后端：timeline 有 visibility 分级（private/l1/l2/l3），但无用户可控的「双态总闸」端点。

**建议：** 按 COWORKER_ATTESTATION_DESIGN §7.0 建设：默认关；开关只管对外出示/verify，积累静默进行。

---

## C. 符合项（哲学已落地，保持）

| # | 项 | 证据 |
|---|----|------|
| C1 | **trust_score 红线成立** | `social_routes.py:12`「红线：不返回 trust_score」 |
| C2 | spread_count 未进任何信任公式，仅作成长激励展示 | `GamePage.ets:184`「信号传播 %d 人」 |
| C3 | PartnerBoardPage 已按合伙人语义收敛 | 文件头注释：「只读 GET /v1/job-posts……不提供发布、候选人和例子职位」；ProfilePage:360 可达 |
| C4 | 企业仅出现在 QCC 背景信息 | App 只调 `/v1/credit/check-company*`；方案 B credit 意图也是查场景标签 |
| C5 | **core:5300 蓝图干净**——陪伴态语义服务面 | 只注册 auth/ask/compliance/game/profile/invitations/device-credentials（`thomas_core/app.py:41-48`），零招聘蓝图 |
| C6 | 全部账号是自然人 | auth 无企业账号类型；share_targets `shared_with_type='career_partner'`（合伙人切片） |
| C7 | 企业创建零审核 | 与「无企业资格审核」一致（但语义应按 A4 归档处理） |

---

## 整改优先级建议

| 序 | 事项 | 工作量 | 优先级 |
|----|------|--------|--------|
| 1 | B1 成长记录 + 复盘界面（timeline 四类事件的终端消费面） | 大 | **P0**——心跳循环补全，终端机业务逻辑完成的主线 |
| 2 | A1 措辞改版（tab/标题/文案 成长叙事） | 小 | **P0**——一次 string 资源替换 |
| 3 | A4d Trust Bridge HR 出口移除 | 小 | **P0**——红线性质 |
| 4 | A2 投递按钮改造/移除 | 小 | P1 |
| 5 | A3 死代码 HR 页面删除 | 小 | P1 |
| 6 | A4a/b 蓝图下线归档 + 注释改写 | 中 | P1 |
| 7 | B2 隐私开关（前后端） | 中 | P1（依赖 B1 的界面形态） |

---

## 修订记录

| 版本 | 日期 | 说明 |
|------|------|------|
| 1.0 | 2026-11-19 | 首次端到端审计：4 违背 / 2 缺失 / 7 符合 |

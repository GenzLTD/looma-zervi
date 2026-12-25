# 诗词主题修复 + 补主题征集 验收脚本

106 真机（`b1cd145`，PR #74）上线后的验收脚本与截图归档。覆盖：

- 管理看板 `/admin`「诗词主题修复」面板（总览、待补诗词、征集审核、活动配置）
- 诗词页 `/poetry`「为诗词补上主题」活动横幅与「我来补一个」入口
- 公开诗词库接口（77,675 首：唐 56,650 / 宋 21,025）与信达雅挑战
- 普通用户提交主题 -> 管理端审核 -> 写入 `poems.theme` 的完整闭环（测试后自动清理）

> 说明：诗词源数据（Chroma `poetry_full`）没有 theme 字段，上线时 77,675 首主题均为空，
> `themed=0` 属于预期，靠管理端标注 + 活动征集逐步补齐。

## 1. verify_direct106.sh

管理台直连 106（`--resolve tspace.genz.ltd:443:106.52.73.17`），绕过 Cloudflare，验证页面、JS 产物与 admin API。

```bash
bash scripts/poetry-theme-acceptance/verify_direct106.sh
```

可选环境变量：`TSPACE_HOST`、`ORIGIN_IP`、`ADMIN_EMAIL`、`ADMIN_PASSWORD`、`API_BASE`、`CHECK_CLOUDFLARE=1`（额外抽样 10 次 Cloudflare 链路）。

## 2. e2e_live.sh

线上完整闭环（走公网 `api.szbolent.com`，需本机有 106 SSH 密钥用于临时签测试用户 JWT 与清理数据）：

```bash
bash scripts/poetry-theme-acceptance/e2e_live.sh
```

可选环境变量：`API_BASE`、`ADMIN_EMAIL`、`ADMIN_PASSWORD`、`SSH_KEY`、`SSH_HOST`、`TEST_USER_EMAIL`、`TEST_THEME`。
脚本通过 `trap` 保证异常退出时也会还原测试诗的 `theme` 并删除测试征集记录。

## 3. ui_check.cjs

无头浏览器登录 `tspace.genz.ltd`，检查 `/admin` 与 `/poetry` 文案并输出截图到 `shots/`：

```bash
cd frontend
npx --yes pnpm install --frozen-lockfile
npx --yes playwright install chromium
cd ..
NODE_PATH=frontend/node_modules node scripts/poetry-theme-acceptance/ui_check.cjs
```

可选环境变量：`ADMIN_EMAIL`、`ADMIN_PASSWORD`、`TSPACE_HOST`、`ORIGIN_IP`、`SHOTS_DIR`、`PLAYWRIGHT_PATH`、`CHECK_CLOUDFLARE=1`。

## 4. 已知环境问题

- `tspace.genz.ltd` 经 Cloudflare 访问时曾出现间歇性 `302 -> dnspod.qcloud.com/static/webblock.html`（抽样 15 次仅 1 次 200），直连 106 与 `api.szbolent.com` 稳定 200。需在 Cloudflare 检查 `tspace` 记录是否残留旧源/旧 A 记录。
- `tspace` 域名按 `admin_console.py` 设计只对管理员开放；普通用户补主题入口需由用户端 App / 其他 Web 入口承载，接口在 `api.szbolent.com` 已就绪。

## 5. 截图

- `shots/01_login.png` 登录页
- `shots/02_after_login.png` 登录后跳转
- `shots/03_admin_full.png` 管理看板整页
- `shots/04_admin_panel.png` 诗词主题修复面板
- `shots/05_poetry.png` 诗词页活动入口

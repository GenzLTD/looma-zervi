#!/usr/bin/env node
/**
 * 无头浏览器验收：登录 tspace 管理台 -> /admin「诗词主题修复」面板 -> /poetry「补主题」活动入口
 *
 * 用法（需先安装 frontend 依赖与 Chromium）:
 *   cd frontend
 *   npx --yes pnpm install --frozen-lockfile
 *   npx --yes playwright install chromium
 *   cd ..
 *   NODE_PATH=frontend/node_modules node scripts/poetry-theme-acceptance/ui_check.cjs
 *
 * 环境变量:
 *   ADMIN_EMAIL / ADMIN_PASSWORD   管理员测试账号
 *   TSPACE_HOST(default tspace.genz.ltd) ORIGIN_IP(default 106.52.73.17)
 *   SHOTS_DIR(default 同目录 shots/) PLAYWRIGHT_PATH(可选，自定义 playwright 模块路径)
 *   CHECK_CLOUDFLARE=1 时改用真实 DNS（会经过 Cloudflare，可能被 302 到备案拦截页）
 */
const fs = require("fs");
const path = require("path");

function loadPlaywright() {
  const candidates = [
    process.env.PLAYWRIGHT_PATH,
    "playwright",
    path.join(__dirname, "../../frontend/node_modules/.pnpm/playwright@1.61.1/node_modules/playwright"),
  ].filter(Boolean);
  for (const c of candidates) {
    try {
      return require(c);
    } catch (e) {
      /* try next */
    }
  }
  return null;
}

const pw = loadPlaywright();
if (!pw || !pw.chromium) {
  console.error("找不到 playwright：请先在 frontend 下安装依赖，或设置 PLAYWRIGHT_PATH / NODE_PATH");
  process.exit(2);
}

const HOST = process.env.TSPACE_HOST || "tspace.genz.ltd";
const IP = process.env.ORIGIN_IP || "106.52.73.17";
const BASE = process.env.TSPACE_BASE || `https://${HOST}`;
const SHOTS = process.env.SHOTS_DIR || path.join(__dirname, "shots");
const ADMIN_EMAIL = process.env.ADMIN_EMAIL || "beta_admin@looma.test";
const ADMIN_PASSWORD = process.env.ADMIN_PASSWORD || "looma123";
fs.mkdirSync(SHOTS, { recursive: true });

(async () => {
  const args = ["--ignore-certificate-errors"];
  if (process.env.CHECK_CLOUDFLARE !== "1") {
    args.push(`--host-resolver-rules=MAP ${HOST} ${IP}`);
  }
  const browser = await pw.chromium.launch({ headless: true, args });
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push("console: " + m.text().slice(0, 200));
  });
  page.on("pageerror", (e) => errors.push("pageerror: " + String(e).slice(0, 200)));
  page.on("requestfailed", (r) => errors.push("reqfail: " + r.url().slice(0, 120) + " " + (r.failure() && r.failure().errorText)));

  const checks = [];
  const expect = (name, ok, detail = "") => {
    checks.push({ name, ok, detail });
    console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " :: " + detail : ""}`);
  };

  await page.goto(`${BASE}/login`, { waitUntil: "networkidle", timeout: 60000 });
  console.log("login url:", page.url(), "| title:", await page.title());
  await page.screenshot({ path: path.join(SHOTS, "01_login.png") });

  await page.fill("input[type=email]", ADMIN_EMAIL);
  await page.fill("input[type=password]", ADMIN_PASSWORD);
  await page.press("input[type=password]", "Enter");
  await page.waitForTimeout(5000);
  console.log("after login url:", page.url());
  await page.screenshot({ path: path.join(SHOTS, "02_after_login.png") });
  expect("管理员登录后进入管理台", /\/admin/.test(page.url()), page.url());

  await page.goto(`${BASE}/admin`, { waitUntil: "networkidle", timeout: 60000 });
  await page.waitForTimeout(3500);
  const adminBody = await page.locator("body").innerText();
  await page.screenshot({ path: path.join(SHOTS, "03_admin_full.png"), fullPage: true });
  for (const kw of ["管理看板", "诗词收录", "诗词主题修复", "待补诗词", "征集审核", "覆盖率", "活动配置"]) {
    expect(`/admin 含「${kw}」`, adminBody.includes(kw));
  }
  const panel = page.getByText("诗词主题修复").first();
  if (await panel.count()) {
    await panel.scrollIntoViewIfNeeded();
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(SHOTS, "04_admin_panel.png") });
  }

  await page.goto(`${BASE}/poetry`, { waitUntil: "networkidle", timeout: 60000 });
  await page.waitForTimeout(3500);
  const poetryBody = await page.locator("body").innerText();
  await page.screenshot({ path: path.join(SHOTS, "05_poetry.png"), fullPage: true });
  for (const kw of ["为诗词补上主题", "我来补一个", "补主题"]) {
    expect(`/poetry 含「${kw}」`, poetryBody.includes(kw));
  }

  const failed = checks.filter((c) => !c.ok);
  console.log(`页面断言: ${checks.length - failed.length}/${checks.length} 通过`);
  if (errors.length) console.log("页面错误:", JSON.stringify(errors.slice(0, 10), null, 1));
  console.log("截图目录:", SHOTS);
  await browser.close();
  if (failed.length || errors.length) process.exitCode = 1;
})().catch((e) => {
  console.error("FAILED", e);
  process.exit(1);
});

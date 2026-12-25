#!/usr/bin/env bash
# 106 真机「诗词主题修复 + 补主题征集」验收脚本（管理台直连 106，绕过 Cloudflare）
#
# 用法:
#   bash scripts/poetry-theme-acceptance/verify_direct106.sh
# 可选环境变量:
#   TSPACE_HOST(default tspace.genz.ltd) ORIGIN_IP(default 106.52.73.17)
#   ADMIN_EMAIL / ADMIN_PASSWORD (管理台管理员测试账号)
#   API_BASE(default https://api.szbolent.com)
#   CHECK_CLOUDFLARE=1 额外抽样 Cloudflare 链路（统计 200 次数）
set -euo pipefail

TSPACE_HOST="${TSPACE_HOST:-tspace.genz.ltd}"
ORIGIN_IP="${ORIGIN_IP:-106.52.73.17}"
TSPACE_BASE="https://${TSPACE_HOST}"
API_BASE="${API_BASE:-https://api.szbolent.com}"
ADMIN_EMAIL="${ADMIN_EMAIL:-beta_admin@looma.test}"
ADMIN_PASSWORD="${ADMIN_PASSWORD:-looma123}"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"

# 直连 106（忽略本机代理与自签证书），Host 仍为 tspace 域名
c() {
  curl -s --noproxy '*' -k --resolve "${TSPACE_HOST}:443:${ORIGIN_IP}" --max-time 25 "$@"
}
api() { curl -s --max-time 25 "$@"; }
code_of() { printf "%s" "$1"; }

echo "== 0. 管理台登录（直连 106）=="
LOGIN_CODE=$(c -X POST -H 'Content-Type: application/json' \
  -d "{\"email\":\"${ADMIN_EMAIL}\",\"password\":\"${ADMIN_PASSWORD}\"}" \
  -o login.json -w "%{http_code}" "$TSPACE_BASE/v1/auth/login")
echo "code=${LOGIN_CODE}"
[ "$LOGIN_CODE" = "200" ] || { cat login.json; exit 1; }
TOKEN="$(python3 -c "import json;print(json.load(open('login.json',encoding='utf-8'))['access_token'])")"
AUTH="Authorization: Bearer ${TOKEN}"

echo "== 1. /login 页面 =="
c -o page.html -w "code=%{http_code} size=%{size_download}\n" "$TSPACE_BASE/login"
grep -o 'assets/index-[^"]*' page.html
JS="$(grep -o 'assets/index-[^"]*\.js' page.html | head -1)"

echo "== 2. 前端 JS 产物（${JS}）=="
c -H 'Accept-Encoding: gzip' -o app.gz -w "code=%{http_code} size=%{size_download}\n" "$TSPACE_BASE/${JS}"
gzip -dc app.gz > app.js 2>/dev/null || cp app.gz app.js
echo "decoded_size=$(wc -c < app.js)"
grep -o "诗词主题修复\|我来补一个\|theme-campaign\|为诗词补上主题\|补主题\|待补诗词\|征集审核" app.js | sort | uniq -c

echo "== 3. /admin、/poetry SPA 回退 =="
c -o admin.html -w "admin=%{http_code} size=%{size_download}\n" "$TSPACE_BASE/admin"
grep -o 'assets/index-[^"]*\.js' admin.html | head -1
c -o poetry.html -w "poetry=%{http_code} size=%{size_download}\n" "$TSPACE_BASE/poetry"
grep -o 'assets/index-[^"]*\.js' poetry.html | head -1

echo "== 4. 管理端：主题总览 =="
c -H "$AUTH" -o summary.json -w "code=%{http_code}\n" "$TSPACE_BASE/v1/admin/poetry/theme-summary"
python3 - <<'PY'
import json
d = json.load(open('summary.json', encoding='utf-8'))
for k in ('total', 'themed', 'missing', 'pending_suggestions', 'approved_suggestions', 'rejected_suggestions', 'contributors'):
    print(' ', k, '=', d.get(k))
print(' campaign:', d.get('campaign'))
print(' themes:', len(d.get('themes') or []), 'distribution:', d.get('distribution'))
PY

echo "== 5. 管理端：待补诗词列表 =="
c -H "$AUTH" -o poems.json -w "code=%{http_code}\n" \
  "$TSPACE_BASE/v1/admin/poetry/poems?missing_theme=1&page=1&page_size=3"
python3 - <<'PY'
import json
d = json.load(open('poems.json', encoding='utf-8'))
print('total:', d.get('total'), 'page:', d.get('page'), 'page_size:', d.get('page_size'))
for it in (d.get('items') or [])[:3]:
    print(' -', it.get('id'), it.get('title'), '/', it.get('author'), '/', it.get('dynasty'),
          'theme=', repr(it.get('theme')), 'sugg=', it.get('suggestion_count'))
PY

echo "== 6. 管理端：活动配置 / 待审征集 =="
c -H "$AUTH" -o campaign.json -w "campaign_code=%{http_code}\n" "$TSPACE_BASE/v1/admin/poetry/theme-campaign"
cat campaign.json; echo
c -H "$AUTH" -o suggestions.json -w "suggestions_code=%{http_code}\n" \
  "$TSPACE_BASE/v1/admin/poetry/theme-suggestions?status=pending"
cat suggestions.json; echo

echo "== 7. 权限：tspace 未授权 / 未登录提交 =="
c -o /dev/null -w "admin_summary_no_auth=%{http_code}\n" "$TSPACE_BASE/v1/admin/poetry/theme-summary"
c -o /dev/null -w "tspace_public_campaign_no_auth=%{http_code}\n" "$TSPACE_BASE/v1/poetry/theme-campaign"

echo "== 8. 公网 api.szbolent.com：公开接口 =="
api -o pub_campaign.json -w "campaign=%{http_code}\n" "$API_BASE/v1/poetry/theme-campaign"
python3 -c "import json;d=json.load(open('pub_campaign.json',encoding='utf-8'));print({k:d.get(k) for k in ('enabled','configured','title','ends_at')});print('progress:',d.get('progress'));print('themes:',len(d.get('themes') or []))"
api -o themes.json -w "themes=%{http_code}\n" "$API_BASE/v1/poetry/themes"
python3 -c "import json;d=json.load(open('themes.json',encoding='utf-8'));print([(t['name'],t['count']) for t in d['themes'][:5]], 'total', len(d['themes']))"
api -o stats.json -w "stats=%{http_code}\n" "$API_BASE/v1/poetry/stats"
python3 -c "import json;d=json.load(open('stats.json',encoding='utf-8'));print('total:',d.get('total'));print('dynasties:',d.get('dynasties'));print('themes:',d.get('themes'))"
api -o next.json -w "next=%{http_code}\n" "$API_BASE/v1/poetry/theme-campaign/next"
python3 -c "import json;d=json.load(open('next.json',encoding='utf-8'));p=d.get('poem') or {};print('poem:',p.get('id'),p.get('title'),p.get('author'),p.get('dynasty'),'theme=',repr(p.get('theme')),'completed=',d.get('completed'))"
api -o browse.json -w "browse=%{http_code}\n" "$API_BASE/v1/poetry/browse?page=1&page_size=2"
api -o search.json -w "search=%{http_code}\n" "$API_BASE/v1/poetry/search?q=%E9%9D%99%E5%A4%9C%E6%80%9D"
python3 - <<'PY'
import json
b = json.load(open('browse.json', encoding='utf-8'))
print('browse total:', b.get('total'), [(i.get('title'), i.get('author')) for i in (b.get('items') or [])[:2]])
d = json.load(open('search.json', encoding='utf-8'))
its = d.get('results') or d.get('items') or d.get('poems') or []
print('search count:', d.get('count', len(its)), 'backend:', d.get('search_backend'))
for i in its[:3]:
    print(' -', i.get('title'), i.get('author'), i.get('dynasty'))
PY
api -o chal.json -w "challenge=%{http_code}\n" "$API_BASE/v1/poetry/challenge/current"
python3 - <<'PY'
import json
d = json.load(open('chal.json', encoding='utf-8'))
r = d.get('round') or {}
p = d.get('poem') or {}
print('round:', {k: r.get(k) for k in ('id', 'title', 'status', 'starts_at', 'ends_at')})
print('poem:', p.get('id'), p.get('title'), p.get('author'))
PY
api -o /dev/null -w "submit_no_auth=%{http_code}\n" -X POST -H 'Content-Type: application/json' \
  -d '{"theme":"山水田园"}' "$API_BASE/v1/poetry/poems/1/theme-suggestions"

if [ "${CHECK_CLOUDFLARE:-0}" = "1" ]; then
  echo "== 9. Cloudflare 链路抽样（10 次 /login）=="
  UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'
  ok=0
  for _ in $(seq 1 10); do
    code=$(curl -s -A "$UA" -o /dev/null --max-time 12 -w "%{http_code}" "$TSPACE_BASE/login" || true)
    printf "%s " "$code"
    [ "$code" = "200" ] && ok=$((ok + 1))
  done
  echo
  echo "cloudflare_200=${ok}/10（若多数为 302 到 dnspod webblock，检查 Cloudflare 是否残留旧源记录）"
fi

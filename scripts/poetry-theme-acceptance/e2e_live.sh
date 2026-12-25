#!/usr/bin/env bash
# 线上完整闭环验收：普通用户补主题 -> 管理端待审 -> 审核通过 -> poems.theme 生效 -> 清理测试数据
#
# 用法:
#   bash scripts/poetry-theme-acceptance/e2e_live.sh
# 环境变量:
#   API_BASE(default https://api.szbolent.com)
#   ADMIN_EMAIL / ADMIN_PASSWORD  管理台管理员测试账号
#   SSH_KEY(default ~/.ssh/id_ed25519_newcloud) SSH_HOST(default ubuntu@106.52.73.17)
#   TEST_USER_EMAIL(default e2e.probe.1109@szbolent.test) 106 上存在的普通测试用户
#   TEST_THEME(default 山水田园)
set -euo pipefail

API_BASE="${API_BASE:-https://api.szbolent.com}"
ADMIN_EMAIL="${ADMIN_EMAIL:-beta_admin@looma.test}"
ADMIN_PASSWORD="${ADMIN_PASSWORD:-looma123}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/id_ed25519_newcloud}"
SSH_HOST="${SSH_HOST:-ubuntu@106.52.73.17}"
TEST_USER_EMAIL="${TEST_USER_EMAIL:-e2e.probe.1109@szbolent.test}"
TEST_THEME="${TEST_THEME:-山水田园}"

WORK="$(mktemp -d)"
PID=""
SID=""
cleanup() {
  if [ -n "$PID" ] && [ -n "$SID" ]; then
    # 清理：还原该诗 theme 并删除测试征集记录（PID/SID 均为接口返回的数字 id）
    ssh -i "$SSH_KEY" -o StrictHostKeyChecking=no "$SSH_HOST" \
      "sqlite3 ~/looma/data/looma.db \"UPDATE poems SET theme='' WHERE id=${PID}; DELETE FROM poetry_theme_suggestions WHERE id=${SID};\"" || true
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT

cd "$WORK"

echo "== 0. 管理员登录（${API_BASE}）=="
LOGIN_CODE=$(curl -s --max-time 25 -X POST -H 'Content-Type: application/json' \
  -d "{\"email\":\"${ADMIN_EMAIL}\",\"password\":\"${ADMIN_PASSWORD}\"}" \
  -o admin_login.json -w "%{http_code}" "$API_BASE/v1/auth/login")
echo "admin_login=${LOGIN_CODE}"
[ "$LOGIN_CODE" = "200" ] || { cat admin_login.json; exit 1; }
ADMIN="$(python3 -c "import json;print(json.load(open('admin_login.json',encoding='utf-8'))['access_token'])")"

echo "== 1. 普通测试用户：在 106 用 .env 临时签 1 小时 JWT =="
ssh -i "$SSH_KEY" -o StrictHostKeyChecking=no "$SSH_HOST" "~/looma/.venv/bin/python - <<'PY'
import os, time, jwt, sqlite3
env = {}
for line in open(os.path.expanduser('~/looma/.env')):
    line = line.strip()
    if line and not line.startswith('#') and '=' in line:
        k, v = line.split('=', 1)
        env[k] = v.strip().strip('\"').strip(\"'\")
secret = env['JWT_SECRET']
alg = env.get('JWT_ALGORITHM', 'HS256')
c = sqlite3.connect(os.path.expanduser('~/looma/data/looma.db'))
row = c.execute(\"SELECT id,email,role,tier FROM users WHERE email='${TEST_USER_EMAIL}'\").fetchone()
if not row:
    raise SystemExit('test user not found: ${TEST_USER_EMAIL}')
print('user_row', row, file=__import__('sys').stderr)
uid, email, role, tier = row
now = int(time.time())
print(jwt.encode({'sub': uid, 'iat': now, 'exp': now + 3600, 'iss': 'looma',
                  'tier': tier or 'free', 'role': role or 'user', 'email': email},
                 secret, algorithm=alg))
PY" > user.jwt 2>user_meta.txt
cat user_meta.txt
U="$(cat user.jwt)"
A="Authorization: Bearer ${ADMIN}"
UH="Authorization: Bearer ${U}"

echo "== 2. 管理端改动前总览 =="
curl -s --max-time 25 -H "$A" "$API_BASE/v1/admin/poetry/theme-summary" -o s0.json
python3 -c "import json;d=json.load(open('s0.json',encoding='utf-8'));print({k:d[k] for k in ('total','themed','missing','pending_suggestions')})"

echo "== 3. 用户端随机取一首待补诗词 =="
curl -s --max-time 25 -H "$UH" "$API_BASE/v1/poetry/theme-campaign/next" -o n.json
python3 -c "import json;d=json.load(open('n.json',encoding='utf-8'));p=d['poem'];print(p['id'],p['title'],p['author'],p['dynasty'],'completed=',d.get('completed'));open('pid.txt','w').write(str(p['id']))"
PID="$(cat pid.txt)"
[[ "$PID" =~ ^[0-9]+$ ]] || { echo "bad poem id: $PID"; exit 1; }

echo "== 4. 用户提交主题（${TEST_THEME}）=="
SUB_CODE=$(curl -s --max-time 25 -H "$UH" -H 'Content-Type: application/json' \
  -d "{\"theme\":\"${TEST_THEME}\",\"note\":\"验收测试，稍后清理\"}" \
  -o sub.json -w "%{http_code}" "$API_BASE/v1/poetry/poems/${PID}/theme-suggestions")
echo "submit=${SUB_CODE}"
cat sub.json; echo
[ "$SUB_CODE" = "201" ] || exit 1
SID="$(python3 -c "import json;print(json.load(open('sub.json',encoding='utf-8'))['suggestion']['id'])")"
[[ "$SID" =~ ^[0-9]+$ ]] || { echo "bad suggestion id: $SID"; exit 1; }

echo "== 5. 管理端待审列表 =="
curl -s --max-time 25 -H "$A" "$API_BASE/v1/admin/poetry/theme-suggestions?status=pending" -o pend.json
python3 -c "import json;d=json.load(open('pend.json',encoding='utf-8'));print('total=',d['total']);[print(' -',i['id'],i['poem_title'],i['theme'],i['user_email']) for i in d['items']]"

echo "== 6. 管理端审核通过 =="
APR_CODE=$(curl -s --max-time 25 -X POST -H "$A" \
  "$API_BASE/v1/admin/poetry/theme-suggestions/${SID}/approve" -o ap.json -w "%{http_code}")
echo "approve=${APR_CODE}"
cat ap.json; echo
[ "$APR_CODE" = "200" ] || exit 1

echo "== 7. 校验 poems.theme 已生效 =="
curl -s --max-time 25 "$API_BASE/v1/poetry/${PID}" -o poem.json
python3 -c "import json;d=json.load(open('poem.json',encoding='utf-8'));print(d.get('id'),d.get('title'),'theme=',repr(d.get('theme')))"

echo "== 8. 用户「我的记录」 =="
curl -s --max-time 25 -H "$UH" "$API_BASE/v1/poetry/theme-suggestions/mine" -o mine.json
python3 -c "import json;d=json.load(open('mine.json',encoding='utf-8'));print([(i['poem_id'],i['theme'],i['status']) for i in d['items'][:3]])"

echo "== 9. 管理端改动后总览 =="
curl -s --max-time 25 -H "$A" "$API_BASE/v1/admin/poetry/theme-summary" -o s1.json
python3 -c "import json;d=json.load(open('s1.json',encoding='utf-8'));print({k:d[k] for k in ('total','themed','missing','pending_suggestions','approved_suggestions','contributors')});print('distribution:',d.get('distribution'))"

echo "== 10. 清理测试数据 =="
ssh -i "$SSH_KEY" -o StrictHostKeyChecking=no "$SSH_HOST" \
  "sqlite3 ~/looma/data/looma.db \"UPDATE poems SET theme='' WHERE id=${PID}; DELETE FROM poetry_theme_suggestions WHERE id=${SID}; SELECT id,title,theme FROM poems WHERE id=${PID}; SELECT COUNT(*) FROM poetry_theme_suggestions;\""
PID=""; SID=""

echo "== 11. 清理后总览 =="
curl -s --max-time 25 -H "$A" "$API_BASE/v1/admin/poetry/theme-summary" -o s2.json
python3 -c "import json;d=json.load(open('s2.json',encoding='utf-8'));print({k:d[k] for k in ('total','themed','missing','pending_suggestions','approved_suggestions')})"

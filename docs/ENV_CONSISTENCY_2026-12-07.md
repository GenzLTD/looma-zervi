# 配置一致性收口（2026-12-07）

> 背景：同一套 looma 后端同时服务 106 真机（境内）与终端机 / 海外站。owner 复核发现
> 同一环境变量被多处按不同默认值解释（见 `OWNER_REVIEW_2026-12-04.md` §15）。本 PR
> 收口三处高风险错配，并新增只读探针把四组区域取值的语义钉死。

## 决策：区域唯一真相源

**`DEPLOY_REGION` 缺失一律按境内 CN。** 全链统一，不再出现「LLM 按 CN、岗位按 US」的
相反解释。显式赋值仍优先（CN / SG / US / EU 等），海外判定集合见 `OVERSEAS_REGIONS`。

| 项 | 修复前 | 修复后 |
|---|---|---|
| `Config.DEPLOY_REGION` 默认 | `US` | `deploy_region()` → `CN` |
| 岗位 `_is_overseas_deploy()` | `(config.get(...) or "US").upper()` | `is_overseas_region(...)`，同源 |
| 核进程 `LLM_PROVIDER_ORDER` | 直接 env 默认 `deepseek,ollama` | 镜像区域策略，海外走 `openai,ollama` |
| compose 注入 | `DEPLOY_REGION=${DEPLOY_REGION:-CN}` 覆盖 `backend/.env` | 移除；`backend/.env` 单一提供 |

**支付闸门未改**：`resolve_region()` 的语义是刻意与部署区域分离的（海外站即使收到
`zh-CN` 浏览器也按美元计费，见 `tests/test_billing_region.py`）。它不是 bug，探针只做观测。

## 探针用法

只读，不写配置、不连库、不发网络请求：

```bash
# 仓库根执行；--json 便于 CI 解析，--strict 让 WARN 也失败
python scripts/check_env_consistency.py
python scripts/check_env_consistency.py --json
python scripts/check_env_consistency.py --strict
```

检查内容：

1. 四组 `DEPLOY_REGION`（unset / CN / SG / US）下 `deploy_region`、宿主 `Config`、
   核 `CoreConfig`、海外判定、计费区域、LLM 越区告警是否全部一致；
2. compose 的 `environment` 是否又用插值覆盖了 `backend/.env`；
3. `FLASK_ENV=production` 且 `PAYMENT_STUB_MODE=true` 时给出 WARN；
4. `DATABASE_PATH` 相对路径按 `backend/` 解析后的绝对路径（提示，不阻断）。

退出码：0 = PASS；1 = FAIL（`--strict` 下 WARN 也算失败）。

## 部署纪律

- 106 真机：`.env` 由 systemd `EnvironmentFile` 读取，`DEPLOY_REGION=CN`（或不设）。
- 终端机 / 海外站：`deploy-overseas.sh` 用 sed 把 `backend/.env` 写成 `SG`，容器从
  `env_file` 读；**不要在 compose `environment` 里重建该键**。
- 新增区域相关开关时必须同时更新 `config.py` 与 `thomas_core/config.py`
  （`tests/test_core_config_parity.py` 锁死逐键一致）。

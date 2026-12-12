"""Shared pytest fixtures for backend tests."""
import os
import tempfile

import pytest

from src.app import create_app


@pytest.fixture(autouse=True)
def _billing_region_baseline(monkeypatch):
    """Pin the billing region to CN for every test.

    Most payment tests assume CN: the WeChat flows, and the region gate's
    passthrough expectations. They used to get that for free because nothing
    read DEPLOY_REGION. Once billing resolution started honouring it, CI set it
    to SG (deploy-overseas.yml) and 14 of those tests broke — the same suite is
    green locally where DEPLOY_REGION is unset.

    So the environment no longer decides. This fixture does, and tests that
    care about overseas semantics override it explicitly — see
    tests/test_billing_region.py, whose deploy_region fixture depends on this
    one to guarantee ordering.
    """
    monkeypatch.setenv("DEPLOY_REGION", "CN")


@pytest.fixture
def app():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.environ["DATABASE_PATH"] = path
    os.environ["JWT_SECRET"] = "test-secret"
    os.environ["WECHAT_DEV_MODE"] = "true"
    os.environ["DEEPSEEK_API_KEY"] = "skip"
    # Payment tests set these via their own fixtures and never restore them.
    # Reset to a clean stub baseline before every app so later tests
    # (e.g. tier gating relying on PAYMENT_STUB_MODE=true) aren't poisoned.
    os.environ["PAYMENT_STUB_MODE"] = "true"
    # backend/.env pins THOMAS_CORE_MODE=http, which sends auth through the
    # core HTTP port (:5300) and 502s every test when no core is running.
    # Tests always run the core in-process.
    os.environ["THOMAS_CORE_MODE"] = "inprocess"
    # 招聘会契约测试需要蓝图；产品默认仍是关闭，见 JOBFAIR_ENABLED。
    os.environ["JOBFAIR_ENABLED"] = "true"
    for _k in (
        "WECHAT_MCHID",
        "WECHAT_APPID",
        "WECHAT_API_V3_KEY",
        "WECHAT_SERIAL_NO",
        "WECHAT_PRIVATE_KEY_PATH",
        "WECHAT_NOTIFY_URL",
        "STRIPE_SECRET_KEY",
        "STRIPE_WEBHOOK_SECRET",
        # backend/.env 的真实企查查令牌会被 load_dotenv(override=True) 灌进进程。
        # 必须在 create_app 之前清掉，_refresh_config 才会把 Config.QCC_AUTH_TOKEN 写成空。
        # 否则契约测试一旦岗位企业名与 companies 表重合，就会带真实令牌打到 agent.qcc.com。
        "QCC_AUTH_TOKEN",
    ):
        os.environ.pop(_k, None)
    application = create_app("testing")
    yield application
    os.unlink(path)


@pytest.fixture
def client(app):
    return app.test_client()

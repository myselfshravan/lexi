"""Shared test helpers. No network, no keys: every test builds a fresh `app`
module from a controlled environment and mocks HTTP."""
import importlib
import os
import sys

import pytest

SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

TEST_SKILL_ID = "amzn1.ask.skill.00000000-test-0000-0000-000000000000"

_LEXI_VARS = ("GROQ_API_KEY", "ALEXA_SKILL_ID", "GROQ_MODEL", "HOME_HUB_TYPE",
              "HOME_HUB_URL", "HOME_HUB_TOKEN", "LEXI_PUBLIC_URL", "LOG_LEVEL",
              "LEXI_LOG_DIR", "RELOAD")


@pytest.fixture
def load_app(monkeypatch, tmp_path):
    """load_app(**env) -> freshly imported `app` module using exactly that env."""
    def _load(**env):
        for k in _LEXI_VARS:
            monkeypatch.delenv(k, raising=False)
        monkeypatch.setenv("LEXI_LOG_DIR", str(tmp_path / "logs"))
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        for name in ("app", "home_hub", "lexi_cli"):
            sys.modules.pop(name, None)
        return importlib.import_module("app")
    yield _load
    for name in ("app", "home_hub", "lexi_cli"):
        sys.modules.pop(name, None)

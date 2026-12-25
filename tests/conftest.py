"""Test setup: import the plugin's modules from the repo root."""

import sys
from pathlib import Path

import pytest
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def hermes_config(monkeypatch):
    """A stand-in for Hermes's config: tests put MCP servers in the dict."""
    config = {}
    package, module = ModuleType("hermes_cli"), ModuleType("hermes_cli.config")
    module.load_config = lambda: config
    package.config = module
    monkeypatch.setitem(sys.modules, "hermes_cli", package)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", module)
    return config


@pytest.fixture(autouse=True)
def _warn_again():
    """A warning is logged once per process; each test starts afresh."""
    for name, module in list(sys.modules.items()):
        if name.endswith("rulesets") and hasattr(module, "_warned"):
            module._warned.clear()


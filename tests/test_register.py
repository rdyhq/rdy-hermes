"""register(ctx) wires five hooks, one prompt section, two skills and one command,
and nothing else."""

import importlib.util
import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_plugin():
    spec = importlib.util.spec_from_file_location(
        "rdy_plugin_under_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeContext:
    def __init__(self, settings=None):
        self.settings = settings or {}
        self.hooks, self.skills, self.commands, self.tools = [], [], [], []
        self.sections = []
        self.child = False
        self.slash, self.env = {}, []

    def in_delegated_child(self):
        return self.child

    def get_config(self, key, default=None):
        return self.settings.get(key, default)

    def register_hook(self, name, callback):
        self.hooks.append((name, callback))

    def register_skill(self, name, path, description="", frontmatter=None):
        self.skills.append((name, Path(path)))

    def register_cli_command(self, name, help, setup_fn, handler_fn=None, description=""):
        self.commands.append((name, setup_fn, handler_fn))

    def register_system_prompt_section(self, id, content, position="after_memory", max_chars=4000):
        self.sections.append((id, content, max_chars))

    def register_command(self, name, handler, description="", args_hint=""):
        self.slash[name] = handler

    def register_session_env(self, names, resolver):
        self.env.append((names, resolver))

    def register_tool(self, *args, **kwargs):
        self.tools.append(args)


HOOKS = ["pre_tool_call", "post_tool_call", "transform_tool_result", "post_compaction",
         "pre_llm_call"]


def test_register_wires_hooks_skills_and_command():
    plugin = _load_plugin()
    ctx = FakeContext()
    plugin.register(ctx)
    assert [name for name, _ in ctx.hooks] == HOOKS
    assert sorted(name for name, _ in ctx.skills) == ["loop", "start"]
    assert all(path.name == "SKILL.md" and path.is_file() for _, path in ctx.skills)
    assert [name for name, _, _ in ctx.commands] == ["rdy"]
    assert list(ctx.slash) == ["rdy"]
    assert [names for names, _ in ctx.env] == [["RDY_ACTOR"]]
    assert ctx.tools == []


def test_hook_accepts_kwargs():
    plugin = _load_plugin()
    ctx = FakeContext()
    plugin.register(ctx)
    callback = ctx.hooks[0][1]
    kinds = {p.kind for p in inspect.signature(callback).parameters.values()}
    assert inspect.Parameter.VAR_KEYWORD in kinds


def test_skill_files_have_names_that_match_their_folders():
    for folder in (ROOT / "skills").iterdir():
        text = (folder / "SKILL.md").read_text(encoding="utf-8")
        assert text.startswith("---\n")
        assert f"\nname: {folder.name}\n" in text


def test_manifest_declares_exactly_the_hooks():
    text = (ROOT / "plugin.yaml").read_text(encoding="utf-8")
    assert "provides_tools: []" in text
    listed = "".join(f"  - {name}\n" for name in HOOKS)
    assert f"provides_hooks:\n{listed}config_schema:\n" in text
    assert "homepage" not in text and "repository" not in text


@pytest.mark.parametrize("missing", ["register_session_env", "register_command"])
def test_hermes_without_these_keeps_the_hooks(missing):
    ctx = FakeContext()
    setattr(ctx, missing, None)
    _load_plugin().register(ctx)
    assert [name for name, _ in ctx.hooks] == HOOKS and ctx.commands


def test_a_taken_name_keeps_the_hooks():
    ctx = FakeContext()

    def refuse(names, resolver):
        raise ValueError("already registered")

    ctx.register_session_env = refuse
    _load_plugin().register(ctx)
    assert [name for name, _ in ctx.hooks] == HOOKS and ctx.commands


def test_the_terminal_gets_the_actor_read_when_the_plugin_loaded():
    ctx = FakeContext({"actor": "agent:gardener"})
    _load_plugin().register(ctx)
    ctx.settings["actor"] = "agent:other"
    ((_, resolve),) = ctx.env
    assert resolve("s1") == {"RDY_ACTOR": "agent:gardener"}

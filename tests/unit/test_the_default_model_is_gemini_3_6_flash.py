"""The product default is Gemini 3.6 Flash everywhere it can be omitted.

The managed gateway, direct-Gemini client, Agent, llm_do, transcription, and
`co ai` must agree. Explicit OpenAI and Gemini 3.8 selections stay untouched:
3.8 is the selectable rollback model, never an implicit fallback. The earlier
defaults, 4 Hydrogen (until 2026-12-25), 3.8 and 3.7, must not come back by a
literal left behind.
"""

import inspect
import re
from pathlib import Path

from connectonion import Agent, llm_do, transcribe
from connectonion.useful_plugins.subagents import _parse_agent_content
from connectonion.cli.co_ai.agent import create_agent
from connectonion.cli.commands.project_cmd_lib import configure_env_for_provider
from connectonion.core.llm import GeminiLLM
from connectonion.llm_do import _unnamed_model
from connectonion.core.usage import (
    DEFAULT_DIRECT_GEMINI_MODEL,
    DEFAULT_MODEL,
    FREE_MANAGED_MODELS,
)
import pytest

# Agents and hosts built here write .co/ under the working directory; each
# test gets its own, not the repository's shared one (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("own_project")


MANAGED_DEFAULT = "co/gemini-3.6-flash"
DIRECT_DEFAULT = "gemini-3.6-flash"
ROLLBACK = "co/gemini-3.8-flash"
ROOT = Path(__file__).resolve().parents[2]


def _model_default(fn):
    return inspect.signature(fn).parameters["model"].default


class TestOmittedModelSelectsGemini36Flash:

    def test_the_shared_constants(self):
        assert DEFAULT_MODEL == MANAGED_DEFAULT
        assert DEFAULT_DIRECT_GEMINI_MODEL == DIRECT_DEFAULT

    def test_agent(self):
        assert _model_default(Agent.__init__) == MANAGED_DEFAULT

    def test_llm_do(self):
        """No name in the signature: outside Codex and Claude Code it is the managed default."""
        assert _model_default(llm_do) is None
        assert _unnamed_model(options=False) == MANAGED_DEFAULT

    def test_co_ai(self):
        assert _model_default(create_agent) == MANAGED_DEFAULT

    def test_transcribe(self):
        assert _model_default(transcribe) == MANAGED_DEFAULT

    def test_direct_gemini(self):
        assert _model_default(GeminiLLM.__init__) == DIRECT_DEFAULT

    def test_every_entry_point_agrees(self):
        assert {
            _model_default(Agent.__init__),
            _unnamed_model(options=False),
            _model_default(create_agent),
            _model_default(transcribe),
            f"co/{_model_default(GeminiLLM.__init__)}",
        } == {MANAGED_DEFAULT}

    def test_model_picker_puts_the_default_first(self):
        assert FREE_MANAGED_MODELS[0] == MANAGED_DEFAULT

    def test_generated_managed_configuration_uses_the_default(self):
        generated = configure_env_for_provider("connectonion", "managed")
        assert f"MODEL={MANAGED_DEFAULT}" in generated

    def test_built_in_auto_clients_use_the_default(self):
        definitions = (ROOT / "connectonion/useful_plugins/builtin_agents").glob("*/AGENT.md")
        models = {_parse_agent_content(path.read_text())[0]["model"] for path in definitions}
        assert models == {MANAGED_DEFAULT}


class TestExplicitModelsStayExplicit:

    def test_openai_is_still_selectable(self):
        agent = Agent("t", api_key="fake_key", model="o4-mini")
        assert agent.llm.model == "o4-mini"

    def test_gemini_38_is_still_a_rollback(self):
        agent = Agent("t", api_key="fake_key", model=ROLLBACK)
        assert agent.llm.model == "gemini-3.8-flash"

    def test_default_and_rollback_are_advertised(self):
        # The default is the one free model; the rollback needs a purchase.
        from connectonion.core.usage import PAID_MANAGED_MODELS

        assert MANAGED_DEFAULT in FREE_MANAGED_MODELS
        assert ROLLBACK in PAID_MANAGED_MODELS


class TestNoEarlierDefaultRemains:
    """Guard the supported source/docs surface without rewriting history."""

    def test_no_source_literal_assigns_an_earlier_default(self):
        assignment = re.compile(
            r"model\s*(?::\s*str\s*)?=\s*['\"](?:co/)?gemini-(?:3\.[78]-flash|4-hydrogen)"
        )
        offenders = []
        for path in (ROOT / "connectonion").rglob("*"):
            if path.suffix not in {".py", ".md"}:
                continue
            if "design-decisions" in path.parts:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if assignment.search(line) and "rollback" not in line.lower():
                    offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        assert offenders == []

    def test_active_docs_do_not_call_an_earlier_model_the_default(self):
        descriptions = []
        paths = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]
        for path in paths:
            relative = path.relative_to(ROOT)
            if relative.parts[:2] in {("docs", "blog"), ("docs", "releases"), ("docs", "design-decisions")}:
                continue
            if relative == Path("docs/releases.md"):  # what earlier releases said
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                lower = line.lower()
                if (
                    any(name in lower for name in ("gemini-3.7-flash", "gemini-3.8-flash", "gemini-4-hydrogen"))
                    and "default" in lower
                    and "rollback" not in lower
                    and "default until" not in lower
                ):
                    descriptions.append(f"{relative}:{number}: {line.strip()}")
        assert descriptions == []


class TestFreeModelsAreATipNotTheDefault:
    """#1869: 1.8.9b10 made co/llama (8B) the default without the owner's decision.
    Free models are what `co status` suggests when the balance is 0."""

    def test_the_free_models_stay_selectable(self):
        # Since 2026-12-21 the backend requires a purchase for llama and gemma
        # too; they stay advertised, on the paid list, and are never the default.
        from connectonion.core.usage import PAID_MANAGED_MODELS

        assert {"co/llama", "co/gemma"} <= set(PAID_MANAGED_MODELS)
        assert MANAGED_DEFAULT not in {"co/llama", "co/gemma"}

    def test_active_docs_do_not_call_llama_the_default(self):
        found = []
        for path in [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]:
            relative = path.relative_to(ROOT)
            if relative.parts[:2] in {("docs", "blog"), ("docs", "releases"), ("docs", "design-decisions")}:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                # "co/llama (default…" or "default is/: co/llama", not a list
                # where Gemini is the default and Llama sits beside it as free.
                if re.search(r"co/llama`?\s*\(default|default(?: model)?(?: is|:)\s*`?co/llama", line, re.I):
                    found.append(f"{relative}:{number}: {line.strip()}")
        assert found == []

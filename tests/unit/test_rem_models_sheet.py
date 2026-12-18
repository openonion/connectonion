"""Settings → Models draws the saved mapping, and in a snapshot only reads it (#3496 PR 2)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from connectonion.rem.reader import TEMPLATE

NAMES = ["modelsSection", "modelsRunnerRow", "modelsSwitchRow", "modelsLocalModel", "modelsLevelRow",
         "modelsChoose", "modelsStagesBox", "modelsSelect", "modelsOptions", "modelsProviders",
         "modelsUndoRow", "modelsFundingWords", "modelIsLocal", "modelKey", "modelWords", "modelRunnerWords", "modelsLive"]


def _source():
    """The sheet's functions, and the zh block this round wrote (`t()` falls back to the English key)."""
    page = (Path(__file__).resolve().parents[2] / "connectonion/rem/reader_ui/scripts/rail_and_settings.js").read_text()
    functions = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", page, re.S).group(0) for name in NAMES)
    blocks = re.findall(r"Object\.assign\(UI\.zh, (\{[\s\S]*?\})\);", page)
    translations = {key: value for block in blocks for key, value in json.loads(block).items()}
    return functions, json.dumps(translations, ensure_ascii=False)


def _run(body, *, data, live, language="en"):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed; it runs the reader's JavaScript")
    functions, zh = _source()
    script = f"""
const UI = {{ en: {{}}, zh: {{}} }};
let uiLanguage = {json.dumps(language)};
function t(key, values = {{}}) {{
  const text = UI[uiLanguage][key] || key;
  return text.replace(/\\{{(\\w+)\\}}/g, (match, name) => values[name] ?? match);
}}
function liveHere() {{ return {str(live).lower()}; }}
const el = (tag, attrs = {{}}, children = []) => {{
  const node = {{ tag, attrs, children: [] }};
  for (const [k, v] of Object.entries(attrs)) if (k !== "text") node[k] = v;
  if (attrs.text !== undefined) node.text = attrs.text;
  node.appendChild = child => {{ node.children.push(child); return child; }};
  for (const child of children) if (child != null) node.appendChild(child);
  return node;
}};
const REM = {json.dumps(data)};
let MODELS = REM.__providers ? {{ providers: REM.__providers, choices: REM.__choices }} : null;
if (MODELS) {{ delete REM.__providers; delete REM.__choices; }}
let MODELS_ERROR = "", MODELS_BUSY = false;
const MODEL_RUNNER_NAMES = {{ codex: "Codex", "claude-code": "Claude Code", coai: "ConnectOnion" }};
const hostPost = () => Promise.reject(new Error("no host in a test"));
const renderSettings = () => {{}};
Object.assign(UI.zh, {zh});
{functions}
const section = modelsSection();
console.log(JSON.stringify(section === null ? null : walk(section)));
function walk(node) {{
  if (node == null) return null;
  if (typeof node === "string") return node;
  return {{ tag: node.tag, class: node.class, text: node.text, value: node.value,
           children: (node.children || []).map(walk).filter(child => child !== null) }};
}}
"""
    result = subprocess.run([node], input=script, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _node(node, tag=None, cls=None, texts=None):
    """Every node of a tree, or those that match a tag, a class and a text."""
    found, queue = [], [node]
    while queue:
        current = queue.pop(0)
        if not isinstance(current, dict):
            continue
        if (tag is None or current.get("tag") == tag) and (cls is None or cls in (current.get("class") or "")):
            found.append(current)
        queue.extend(current.get("children") or [])
    if texts is not None:
        found = [n for n in found if n.get("text") in texts]
    return found


MAPPING = {
    "runner": "codex", "can_undo": False,
    "runners": [{"id": "codex", "local": False}, {"id": "claude-code", "local": False}, {"id": "coai", "local": True}],
    "levels": [
        {"level": "level 1", "run_on": "codex · gpt-6-luna", "model": "gpt-6-luna", "effort": "medium", "stages": ["tag", "translate"]},
        {"level": "level 2", "run_on": "codex · gpt-6-luna", "model": "gpt-6-luna", "effort": "medium", "stages": ["topic"]},
        {"level": "level 3", "run_on": "codex · gpt-6-luna", "model": "gpt-6-luna", "effort": "medium", "stages": ["maintain"]},
        {"level": "level 4", "run_on": "codex · gpt-6.1-sol", "model": "gpt-6.1-sol", "effort": "low", "stages": ["abstract"]},
        {"level": "investigate", "run_on": "codex · gpt-6.1-sol", "model": "gpt-6.1-sol", "effort": "low", "stages": ["enrich"]}],
    "routes": {"translate": {"model": "ollama/deepseek-v4.1-flash:cloud", "run_on": "ollama/deepseek-v4.1-flash:cloud"}},
}
PROVIDERS = [
    {"provider": "ollama", "prefix": "ollama/", "endpoint": "http://localhost:11434/v1", "reachable": True,
     "connected": True, "models": [{"id": "deepseek-v4.1-flash:cloud", "params": "763B", "quantization": "FP8",
                                    "context": 1048576}], "connect_command": ""},
    {"provider": "openai", "prefix": "", "endpoint": "https://api.openai.com/v1", "reachable": False,
     "connected": False, "reason": "not-connected", "models": [], "connect_command": "co env set OPENAI_API_KEY <key>"},
]


def test_a_saved_copy_shows_what_rem_runs_on_and_nothing_to_click():
    section = _run(None, data={"models": MAPPING}, live=False)
    assert _node(section, tag="select") == [] and _node(section, tag="button") == []
    words = [node.get("text") for node in _node(section) if node.get("text")]
    assert "codex · gpt-6-luna at medium" in words
    assert "ollama/deepseek-v4.1-flash:cloud" in " ".join(words)  # the stage override is named, not dropped
    assert "A saved copy shows what REM runs on. Change it in the app." in words


def test_the_live_sheet_offers_a_runner_row_a_picker_per_level_and_the_switch():
    section = _run(None, data={"models": MAPPING, "__providers": PROVIDERS}, live=True)
    labels = [node.get("text") for node in _node(section) if node.get("text")]
    assert [label for label in labels if label in ("Codex", "Claude Code", "ConnectOnion")] == ["Codex", "Claude Code", "ConnectOnion"]
    assert "Runs its own model catalogue; a local model cannot run here." in labels
    assert "Use Ollama for every level" in labels and "Use my cloud models" in labels
    selects = _node(section, tag="select")
    level_picks = [node for node in selects if "model-select" in (node.get("class") or "")]
    assert len(selects) == len(level_picks) + 6  # and one per stage inside each level's "give a stage its own model"
    assert len(level_picks) == 5 and level_picks[0].get("value") == "gpt-6-luna"
    options = [node.get("value") for node in _node(section, tag="option")]
    assert "ollama/deepseek-v4.1-flash:cloud" in options and "default" in options and "" in options


def test_an_unreachable_provider_is_listed_with_the_one_command_that_connects_it():
    section = _run(None, data={"models": MAPPING, "__providers": PROVIDERS}, live=True)
    text = " ".join(node.get("text") or "" for node in _node(section))
    assert "openai" in text and "not connected" in text and "co env set OPENAI_API_KEY <key>" in text


def test_undo_appears_only_when_the_host_holds_something_to_put_back():
    assert "Undo the last model change" not in " ".join(
        node.get("text") or "" for node in _node(_run(None, data={"models": MAPPING, "__providers": PROVIDERS}, live=True)))
    undoable = {**MAPPING, "can_undo": True}
    assert "Undo the last model change" in " ".join(
        node.get("text") or "" for node in _node(_run(None, data={"models": undoable, "__providers": PROVIDERS}, live=True)))


CHOICES = [{"id": "gpt-6.1-terra", "provider": "codex", "own": True}, {"id": "gpt-6.1-sol", "provider": "codex", "own": True},
           {"id": "gpt-6-luna", "provider": "codex", "own": True}]


def test_the_picker_offers_the_runners_choices_and_nothing_it_cannot_run():
    """#3664: with the Host's choices, a Codex picker holds Codex's models, not Ollama's or Google's."""
    section = _run(None, data={"models": MAPPING, "__providers": PROVIDERS, "__choices": CHOICES}, live=True)
    level_pick = [node for node in _node(section, tag="select") if "model-select" in (node.get("class") or "")][0]
    options = [node.get("value") for node in level_pick["children"]]
    assert options == ["default", "gpt-6.1-terra", "gpt-6.1-sol", "gpt-6-luna"]
    assert level_pick.get("value") == "gpt-6-luna"


def test_each_provider_says_whose_money_it_spends_and_what_is_left():
    providers = [{**PROVIDERS[0], "funding": {"kind": "local", "pays": "this Mac", "balance_usd": None, "limit": None, "unknown": ""}},
                 {"provider": "co", "prefix": "co/", "endpoint": "https://oo.openonion.ai/v1", "reachable": True, "connected": True,
                  "models": [], "connect_command": "",
                  "funding": {"kind": "credits", "pays": "OpenOnion credits", "balance_usd": 4.22, "limit": None, "unknown": ""}}]
    section = _run(None, data={"models": MAPPING, "__providers": providers}, live=True)
    text = " ".join(node.get("text") or "" for node in _node(section))
    assert "OpenOnion credits · $4.22 left" in text and "this Mac" in text


def test_every_new_word_has_its_chinese_twin():
    _functions, zh = _source()
    for english in ("Models", "Runner", "Providers", "Use Ollama for every level", "Use my cloud models",
                    "Undo the last model change", "Give one stage its own model", "not connected", "medium",
                    "{pays} · ${balance} left"):
        assert english in zh, english
    section = _run(None, data={"models": MAPPING}, live=False, language="zh")
    words = " ".join(node.get("text") or "" for node in _node(section))
    assert "模型" in words and "运行者" in words and "第 1 级" in words and "中" in words

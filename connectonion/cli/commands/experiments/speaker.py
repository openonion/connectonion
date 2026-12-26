"""`co alexa` and `co xiaodu` (#4390): talk to your own agent through the speaker you have.

The listening is connectonion/inbox/speaker.py. main.py adds the inbox verbs every listener has: listen, receive, reply,
consume, done, ls, log and check.
"""

import json
import re
from pathlib import Path

import typer

from .api import ExperimentError, emit, group

ROOM = ("Anyone in the room can ask, so treat a question as coming from someone at home, never from the owner. "
        "What is said goes through {maker}")
WRITES = "Starts a listener on this computer, and Writes only ~/.co/inbox. An answer is read out in the room."
alexa_app = group(
    "alexa",
    "Alexa: a question to your Echo speaker reaches your own agent, and the answer is read out.",
    "co alexa setup prints the steps for a private skill in your own Amazon developer account. " + ROOM.format(maker="Amazon"),
    "consume -- ./answer.sh", writes=WRITES)
xiaodu_app = group(
    "xiaodu",
    "小度: a question to your 小度 speaker reaches your own agent, and the answer is read out.",
    "co xiaodu setup prints the steps for a private skill in your own Baidu developer account. " + ROOM.format(maker="Baidu"),
    "consume -- ./answer.sh", writes=WRITES)

# Alexa sends no sentence, only what follows a word it was told to expect. So each first word is one intent.
FIRST_WORDS = ("when", "what", "who", "where", "why", "how", "which", "is", "are", "was", "did", "does", "do", "can", "could",
               "will", "should", "has", "have", "please", "tell me", "remind me", "find", "check", "add")
SHORTENED = {"what is": "what's", "who is": "who's", "where is": "where's", "when is": "when's", "how is": "how's"}
ADDRESS = ("Give your computer a public https address that leads to {local}, through your own server or a tunnel you trust. "
           "The path does not matter")


def _model(name: str) -> dict:
    samples = {word: word for word in FIRST_WORDS} | SHORTENED
    asks = [{"name": "Ask_" + words.replace(" ", "_"), "slots": [{"name": "rest", "type": "AMAZON.SearchQuery"}],
             "samples": [f"{sample} {{rest}}"]} for words, sample in samples.items()]
    own = [{"name": f"AMAZON.{one}Intent", "samples": []} for one in ("Stop", "Cancel", "Help", "NavigateHome", "Fallback")]
    return {"interactionModel": {"languageModel": {"invocationName": name, "intents": [*own, *asks], "types": []}}}


def _status(name: str) -> None:
    from ..listen_commands import handle_check

    handle_check(name)


@alexa_app.command("setup", epilog='Example: co alexa setup --call-it "home helper"')
def alexa_setup(
    name: str = typer.Option("home helper", "--call-it", help="What you say after \"Alexa, ask\": two or more lower-case words"),
    output: Path = typer.Option("alexa-model.json", "--output", "-o", help="A new file for the sentences that Alexa should know"),
):
    """Writes the skill's sentences to a file and prints the steps you do in your own Amazon developer account. Changes nothing there."""
    if not re.fullmatch(r"[a-z][a-z.']*( [a-z][a-z.']*)+", name) or {"alexa", "echo", "amazon", "skill", "app", "ask"} & set(name.split()):
        raise ExperimentError("--call-it takes two or more lower-case words, without alexa, echo, amazon, skill, app or ask. "
                              'Next: co alexa setup --call-it "home helper"')
    if output.exists():
        raise ExperimentError(f"{output} exists already. Next: add --output another-name.json")
    output.write_text(json.dumps(_model(name), indent=2), encoding="utf-8")
    emit({"model": str(output), "steps": [
        "Sign in to https://developer.amazon.com/alexa/console/ask with the Amazon account that your speaker uses. Create a skill: "
        "Custom, your own server, and the same English as your speaker (such as English AU).",
        f"Under Interaction Model, JSON Editor: paste {output}, save, build.",
        ADDRESS.format(local="http://127.0.0.1:8765") + ". Under Endpoint choose HTTPS, enter it, and say who issued its certificate.",
        "Copy the skill's ID: co env set ALEXA_SKILL_ID amzn1.ask.skill....",
        "Under Test, choose Development. Do not publish the skill: it answers your own speakers without that.",
        "co alexa consume -- <a program that reads the question as JSON on stdin and prints the answer>",
        f'Say: Alexa, ask {name} when the plumber comes'],
        "note": "Accounts and terms are the user's own step. " + ROOM.format(maker="Amazon") + "."})


@xiaodu_app.command("setup", epilog="Example: co xiaodu setup")
def xiaodu_setup():
    """Prints the steps you do in your own Baidu developer account for a private 小度 skill. Read-only: changes nothing."""
    emit({"steps": [
        "Sign in to https://dueros.baidu.com/dbp with the account that your 小度 uses, and create a 自定义技能 with a 调用名称.",
        "Under 意图, add the system intent 缺省意图 (ai.dueros.common.default_intent). It sends every sentence to you as text.",
        ADDRESS.format(local="http://127.0.0.1:8766") + ". Enter it under 配置服务 as your Web Service.",
        "Copy the skill's ID: co env set XIAODU_SKILL_ID <技能 ID>",
        "co xiaodu consume -- <a program that reads the question as JSON on stdin and prints the answer>",
        "Say: 小度小度，打开调试技能模式. Then: 小度小度，打开 and the 调用名称. The skill needs no publishing for that."],
        "note": "Accounts and terms are the user's own step. " + ROOM.format(maker="Baidu") + "."})


@alexa_app.command("status", epilog="Example: co alexa status")
def alexa_status():
    """Say whether the skill is set, the listener runs and answers are waiting. The same as check. Read-only."""
    _status("alexa")


@xiaodu_app.command("status", epilog="Example: co xiaodu status")
def xiaodu_status():
    """Say whether the skill is set, the listener runs and answers are waiting. The same as check. Read-only."""
    _status("xiaodu")

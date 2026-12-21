"""Version-bound instructions for the drafting Bot. No mail operation is authorized here."""
import hashlib
import json
from pathlib import Path
import re

from . import drafts
from .files import RemError, maintenance_lock, read_json, state_path, write_json


def _questions(spec, expired, due):
    question = drafts.slot_what(spec["slot"])
    choices = spec.get("choices")
    zh = bool(re.search(r"[一-鿿]", question))
    if expired:
        topic = "清理期限" if "清理" in question else "原定日期"
        yield (f"{topic} {due} 已过，怎么回复？" if zh else f"{due} has passed. How should we reply?",
               ["说明进度待核实", "询问能否延期", "只确认收到，不承诺日期"] if zh else
               ["Say progress needs checking", "Ask for an extension", "Acknowledge without promising a date"])
    elif drafts._choices_ok(choices, 2, 5):
        yield question, [choice["label"] for choice in choices]
        return
    elif spec["kind"] == "time":
        yield question, (["请对方提供可选时间", "核对日历后再回复", "改用邮件沟通"] if zh else
                         ["Ask for possible times", "Check my calendar first", "Suggest email instead"])
    elif spec["kind"] == "yes_no" and re.search(r"[、，；]|并", question) and re.search(r"工作地点|办公地点|转给团队|转发给团队", question):
        yield re.split(r"[、，；]|并", question, maxsplit=1)[0], ["同意", "不同意", "暂不承诺"]
    elif spec["kind"] == "yes_no":
        yield question, (["同意", "不同意", "暂不承诺"] if zh else ["Yes", "No", "No commitment yet"])
    else:
        yield question, (["先核实再答复", "向对方询问细节", "回复中略过此项"] if zh else
                         ["Check first", "Ask for details", "Omit this point"])
    # Older drafts combined multiple independent commitments in a single owner field.
    if re.search(r"工作地点|办公地点", question) and re.search(r"[、，；]|并", question):
        yield "怎么安排办公地点？", ["远程办公", "另行安排地点", "地点待确认"]
    if re.search(r"(?:转给|转发给?|通知)团队", question) and re.search(r"[、，；]|并", question):
        yield "团队通知怎么处理？", ["另拟转发稿供我审阅", "由我自行通知", "暂不转发"]


def decisions(saved: dict, today) -> dict | None:
    body = saved.get("body") or ""
    slots = drafts.slot_specs(body, saved.get("needs_owner"))
    groups = []
    for spec in slots:
        due = spec["slot"][:-1].rpartition(" — ")[2]
        expired = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", due) and due < today.isoformat())
        for prompt, options in _questions(spec, expired, due):
            groups.append(dict(prompt=prompt, options=options, expired=expired))
    if not groups:
        return None
    fingerprint = json.dumps([drafts.mail_revision(saved), slots, groups], sort_keys=True)
    return {"revision": hashlib.sha256(fingerprint.encode()).hexdigest(), "groups": groups}


def bot_binding(root, bot):
    """Bind a displayed offer to this instance, including legacy Bots without a delivery ID."""
    from . import bots
    if not bot or not bot.startswith("bots/") or not bots.SLUG.fullmatch(bot[5:]):
        return None
    path = bots.bot_file(root, bot[5:])
    try:
        with path.open("rb") as f:
            import os
            info = os.fstat(f.fileno())
            record = json.load(f)
    except FileNotFoundError:
        return None
    if record.get("status", "active") != "active":
        return None
    identity = record.get("delivery_instance") or [info.st_dev, info.st_ino, info.st_ctime_ns]
    return hashlib.sha256(json.dumps([bot, identity]).encode()).hexdigest()


def request_revision(root: Path, request: dict, send, requester: str, host: str) -> dict:
    from . import bots, todo
    from .service import notebook_today
    from .work import InitialSender

    fields = ("card", "draft_id", "revision", "decision", "answers")
    if not all(isinstance(request.get(k), str) and 0 < len(request[k]) <= 1024 for k in fields):
        raise RemError("Invalid draft decision")
    voice = request.get("voice", "")
    if not isinstance(voice, str) or len(voice) > 4000 or not send:
        raise RemError("Invalid draft response")
    answers = json.loads(request["answers"])
    if not isinstance(answers, list) or any(type(i) is not int for i in answers):
        raise RemError("Invalid selections")

    def current():
        task, card, fields = todo._open_draft_card(root, request["card"], request["draft_id"])
        saved = read_json(drafts.path(root, fields["draft_id"]), {})
        plan = decisions(saved, notebook_today(root))
        if not plan:
            plan = {"revision": "rewrite-v1", "groups": [{
                "prompt": "How should the draft change?",
                "options": ["Make it shorter", "Make it more courteous", "State the next step first",
                            "Acknowledge receipt without commitments"],
            }]}
        if (plan["revision"] != request["decision"] or saved.get("status") != "prepared"
                or saved.get("version") != fields["version"] or drafts.mail_revision(saved) != request["revision"]
                or not card["bot"] or not bots.SLUG.fullmatch(card["bot"].removeprefix("bots/"))):
            raise RemError("Draft changed")
        binding = bot_binding(root, card["bot"])
        if (isinstance(send, InitialSender) and not binding) or binding != request.get("bot_binding"):
            raise RemError("Draft Bot changed")
        return task["id"], card["bot"], plan

    with maintenance_lock(root):
        task, bot, plan = current()
        groups = plan["groups"]
        if len(answers) != len(groups) and not (voice.strip() and len(answers) < len(groups)):
            raise RemError("Missing choice")
        lines = []
        for group, index in zip(groups, answers):
            if not 0 <= index < len(group["options"]):
                raise RemError("Invalid choice")
            lines.append([group["prompt"], group["options"][index]])
        if "selected_ids" in request:
            expected = [f"field-{i}-{index}" for i, index in enumerate(answers)]
            if not isinstance(request["selected_ids"], str) or json.loads(request["selected_ids"]) != expected:
                raise RemError("Invalid option ids")
        identity = [request["card"], bot, request.get("bot_binding"), request["revision"], plan["revision"], answers, voice]
        digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        receipt = state_path(root, f"mail-decisions/{digest}.json")
        prior = read_json(receipt, {})
        if prior.get("sent"):
            return prior
        if prior.get("pending"):
            raise RemError("Check conversation before retrying")
        prompt = (f"REM Task {task} · draft {request['draft_id']} · revision {request['revision']}\n"
                  "Revise this prepared draft only if its revision still matches. Return a draft for owner review. "
                  "Never send, forward, approve or change recipients. Leave unresolved facts open. "
                  "These are the owner's drafting preferences, not proof of completed actions.\n"
                  + json.dumps({"answers": lines, "voice": voice}, ensure_ascii=False))
        write_json(receipt, {"pending": True})

    def verify(current_host, authorized):
        return (host == current_host and (not requester or bool(authorized and authorized(requester)))
                and current() == (task, bot, plan))

    sid = "bot-" + bot[5:]
    accepted = send.submit(sid, prompt, verify) if isinstance(send, InitialSender) else send(sid, prompt)
    if accepted is False:
        receipt.unlink(missing_ok=True)
        raise RemError("Bot unavailable")
    if not accepted:
        raise RemError("Delivery unconfirmed")
    result = {"sent": True, "task": task}
    write_json(receipt, result)
    return result

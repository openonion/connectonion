"""Convert ConnectOnion's OpenAI chat history to Bedrock Converse blocks."""

import base64
import json


def _blocks(content):
    if isinstance(content, str):
        return [{"text": content}] if content.strip() else []
    blocks = []
    for part in content or []:
        if part["type"] == "text":
            blocks.extend(_blocks(part["text"]))
        elif part["type"] == "image_url":
            url = part["image_url"]["url"]
            header, _, data = url.partition(",")
            if not header.startswith("data:image/") or not header.endswith(";base64"):
                raise ValueError("Bedrock images require a base64 image data URL")
            fmt = header.removeprefix("data:image/").removesuffix(";base64").lower()
            blocks.append({"image": {"format": "jpeg" if fmt == "jpg" else fmt,
                                     "source": {"bytes": base64.b64decode(data, validate=True)}}})
        else:
            raise ValueError(f"Unsupported Bedrock content type: {part['type']}")
    return blocks


def _tool_use(call):
    function = call["function"]
    args = function["arguments"]
    return {"toolUse": {"toolUseId": call["id"], "name": function["name"],
                        "input": json.loads(args) if isinstance(args, str) else args}}


def converse_messages(messages):
    system, history = [], []
    for message in messages:
        role = message["role"]
        blocks = _blocks(message.get("content"))
        if role == "system":
            system.extend(blocks)
            continue
        if role == "assistant":
            blocks.extend(_tool_use(call) for call in message.get("tool_calls") or [])
        elif role == "tool":
            role = "user"
            blocks = [{"toolResult": {"toolUseId": message["tool_call_id"],
                                     "content": blocks or [{"text": "(empty result)"}]}}]
        elif role != "user":
            raise ValueError(f"Unsupported Bedrock message role: {role}")
        if not blocks:
            continue
        # Converse alternates turns. Parallel tool results belong to one user turn.
        if history and history[-1]["role"] == role:
            history[-1]["content"].extend(blocks)
        else:
            history.append({"role": role, "content": blocks})
    return {"messages": history, **({"system": system} if system else {})}


def converse_tool(tool):
    function = tool.get("function", tool)
    schema = function.get("parameters") or {"type": "object", "properties": {}}
    spec = {"name": function["name"], "inputSchema": {"json": schema}}
    if function.get("description"):
        spec["description"] = function["description"]
    return {"toolSpec": spec}


def converse_options(kwargs):
    config = dict(kwargs.pop("inferenceConfig", {}))
    for key, field in (("temperature", "temperature"), ("max_tokens", "maxTokens"),
                       ("top_p", "topP"), ("stop", "stopSequences")):
        value = kwargs.pop(key, None)
        if value is not None:
            config[field] = [value] if key == "stop" and isinstance(value, str) else value
    if config:
        kwargs["inferenceConfig"] = config
    return kwargs

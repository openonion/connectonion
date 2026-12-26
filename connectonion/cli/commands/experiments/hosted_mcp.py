"""One maker's hosted MCP server, over HTTP: ask which tools it has, call one.

This is the client side of MCP's Streamable HTTP transport:
https://modelcontextprotocol.io/specification/2025-06-18/basic/transports
"""

import json

import httpx

from .api import ExperimentError, emit, mutation, request

PROTOCOL = "2025-06-18"


class HostedMcp:
    def __init__(self, maker: str, command: str, url: str, authorization: str, seconds: float = 60):
        from .... import __version__

        self.maker, self.url, self.seconds = maker, url, seconds
        self.next_step, self.list_tools = f"{command} --help", f"{command} tools"
        self.headers = {"Authorization": authorization, "Accept": "application/json, text/event-stream"}
        self.sent = 0
        hello = self._ask("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                         "clientInfo": {"name": "co", "version": __version__}})
        self.headers["MCP-Protocol-Version"] = str(hello.get("protocolVersion") or PROTOCOL)
        self._post({"method": "notifications/initialized"})

    def _post(self, message: dict):
        try:
            response = request(self.url, method="POST", body={"jsonrpc": "2.0", **message}, headers=self.headers,
                               timeout=self.seconds, whole=True)
        except httpx.TimeoutException:
            raise ExperimentError(f"No answer from {self.maker} in {self.seconds:.0f} seconds. If this was a write, it "
                                  f"may have happened: look before you repeat it. Next: {self.next_step}") from None
        if response.headers.get("mcp-session-id"):
            self.headers["Mcp-Session-Id"] = response.headers["mcp-session-id"]
        return response

    def _ask(self, method: str, params: dict) -> dict:
        self.sent += 1
        response = self._post({"id": self.sent, "method": method, "params": params})
        for message in _messages(response):
            if not isinstance(message, dict) or message.get("id") != self.sent:
                continue  # the server may send progress and log lines before its answer
            error = message.get("error")
            if isinstance(error, dict):
                raise ExperimentError(f"{self.maker} refused: {error.get('message')} (code {error.get('code')}). "
                                      f"Next: {self.next_step}", status=error.get("code"))
            if isinstance(message.get("result"), dict):
                return message["result"]
        raise ExperimentError(f"{self.maker} sent something that is not an MCP answer. Next: {self.next_step}")

    def tools(self) -> dict:
        """Every tool the server offers now, by name, with its description and inputSchema."""
        found, cursor = {}, None
        while True:
            page = self._ask("tools/list", {"cursor": cursor} if cursor else {})
            found.update({tool["name"]: tool for tool in page.get("tools") or []})
            cursor = page.get("nextCursor")
            if not cursor:
                return found

    def call(self, tool: str, arguments: dict):
        """The tool's own data: its JSON where it sends JSON, else its text."""
        result = self._ask("tools/call", {"name": tool, "arguments": arguments})
        text = "\n".join(part.get("text") or "" for part in result.get("content") or [])
        if result.get("isError"):
            raise ExperimentError(f"{self.maker} could not do this: {text[:500]} Next: {self.next_step}")
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        try:
            return json.loads(text)
        except ValueError:
            return text


def _messages(response) -> list:
    """The JSON-RPC messages in an answer, which comes as one JSON object or as an event stream."""
    if response.headers.get("content-type", "").startswith("text/event-stream"):
        events = response.content.decode("utf-8", "replace").replace("\r\n", "\n").split("\n\n")
        bodies = ["\n".join(line[5:].lstrip() for line in event.split("\n") if line.startswith("data:"))
                  for event in events]
    else:
        bodies = [response.content.decode("utf-8", "replace")]
    try:
        return [json.loads(body) for body in bodies if body.strip()]
    except ValueError:
        return []


def misfit(tool: dict, arguments: dict) -> str:
    """What is wrong with these inputs according to the server's own schema, or nothing."""
    schema = tool.get("inputSchema") or {}
    unknown = sorted(set(arguments) - set(schema.get("properties") or {}))
    missing = sorted(set(schema.get("required") or []) - set(arguments))
    return "; ".join([f"no input called {name}" for name in unknown] + [f"{name} is missing" for name in missing])


def show_tools(server: HostedMcp, word: str = None) -> None:
    """All tools in one line each, or those with the word in full, inputs included."""
    found = server.tools()
    if word:
        emit([tool for name, tool in found.items() if word.lower() in f"{name} {tool.get('description')}".lower()])
    else:
        emit([{"name": name, "description": (tool.get("description") or "").split("\n")[0][:120]}
              for name, tool in found.items()])


def json_inputs(inputs: str) -> dict:
    try:
        arguments = json.loads(inputs)
    except ValueError as error:
        raise ExperimentError(f"The inputs are not valid JSON: {error}. Give them like '{{\"id\": 1}}'") from None
    if not isinstance(arguments, dict):
        raise ExperimentError("The inputs must be a JSON object, like '{\"id\": 1}'")
    return arguments


def may_run(server: HostedMcp, tool: str, arguments: dict, yes: bool, note: str) -> bool:
    """Check any tool's inputs against the server's list, and preview it unless it only reads or --yes was given."""
    found = server.tools().get(tool)
    if not found:
        raise ExperimentError(f"{server.maker} has no tool called {tool}. Next: {server.list_tools}")
    if wrong := misfit(found, arguments):
        raise ExperimentError(f"{tool}: {wrong}. Next: {server.list_tools} {tool}")
    if (found.get("annotations") or {}).get("readOnlyHint") is True:
        return True
    return mutation(yes, f"Run {tool} in your {server.maker} account", arguments, {"does": found.get("description")}, note)

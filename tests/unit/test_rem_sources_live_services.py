"""#3864: co rem sources names the services REM reads live, and how to connect them."""


def test_notion_jira_and_onenote_are_listed_with_their_state(monkeypatch):
    from connectonion.rem import connections
    monkeypatch.setattr(connections, "other_services", lambda: [
        {"id": "notion", "state": "Not connected", "command": "co auth notion"},
        {"id": "jira", "state": "Credentials saved", "command": "co jira verify --help"},
        {"id": "slack", "state": "Not connected", "command": "co auth slack"}])
    monkeypatch.setattr(connections, "oauth_state", lambda record, scopes: "Connected")
    monkeypatch.setattr(connections, "resolve_provider_credentials", lambda key: None)
    rows = connections.live_services({"gmail": {}})
    assert set(rows) == {"onenote", "notion", "jira"}
    assert rows["notion"] == {"read": "live, when a task asks", "state": "Not connected", "next": "co auth notion"}
    assert "next" not in rows["jira"] and rows["onenote"]["state"] == "Connected"

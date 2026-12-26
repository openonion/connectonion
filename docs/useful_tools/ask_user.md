# ask_user

Ask the user a question during agent execution via connection.

## Usage

**Option 1: Import directly**

```python
from connectonion.useful_tools import ask_user

agent = Agent("assistant", tools=[ask_user])
```

**Option 2: Copy and customize**

```bash
co copy ask_user
```

```python
from tools.ask_user import ask_user  # Your local copy

agent = Agent("assistant", tools=[ask_user])
```

## Quick Start

```python
from connectonion.useful_tools import ask_user

agent = Agent("assistant", tools=[ask_user])
agent.input("Help me choose a programming language")
# Agent can now ask user questions mid-execution
```

## How It Works

When the agent calls `ask_user`, it:
1. Sends an `ask_user` event via `agent.connection`
2. Waits for user response
3. Returns the answer to the agent

```
Agent calls ask_user("What color?", ["red", "blue"])
    ↓
connection.send({ type: "ask_user", question: "...", options: [...] })
    ↓
connection.receive() ← waits for response
    ↓
Returns answer to agent
```

## On a Host: the Trust Agent first

When the agent runs on a Host, in the owner's own session, a question with
options goes to the Host's Trust Agent before it reaches the owner. With
[`trust_model:`](../network/host-config.md#trust-agent) in `host.yaml` a model reads
the owner's rules. When one of them settles it, the answer comes back with that rule:

```
Yes

Answered by the Trust Agent, not by the owner. It goes by people/mira-osei.policy.md: "demo schedule: flows by itself, the owner chose that"
```

A refusal starts with `NO.` and tells the agent not to try another way.
Everything else reaches the owner as before. That includes every question about
money, permanent deletion, passwords or trust, every form (`fields`), every
question without options or with `multi_select`, and every question in someone
else's session.

Who answered, and why, is one line in `co approvals`. An answer to a question
about a password or key is not written down, and neither is a form.

At night REM turns the owner's lasting answers into rules, so the same question
need not reach them again.

Try a question without asking anyone: [`co trust ask`](../cli/trust.md#test-a-decision-co-trust-ask).

## Parameters

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `question` | `str` | Yes | The question to ask |
| `options` | `list[str]` | Yes | List of choices for the user to select from |
| `multi_select` | `bool` | No | Allow multiple selections (default: False) |

## Examples

```python
# Single choice
color = ask_user("Pick a color", options=["Red", "Green", "Blue"])

# Multiple choice
languages = ask_user(
    "Which languages do you know?",
    options=["Python", "JavaScript", "Rust", "Go"],
    multi_select=True
)

# Yes/No
confirm = ask_user("Proceed with deployment?", options=["Yes", "No"])
```

## Frontend Integration

The frontend receives this event:

```json
{
  "type": "ask_user",
  "question": "Pick a color",
  "options": ["Red", "Green", "Blue"],
  "multi_select": false
}
```

And responds with:

```json
{
  "answer": "Blue"
}
```

## Requirements

- Requires `agent.connection` to be set (works with hosted agents)
- Frontend must handle `ask_user` event type

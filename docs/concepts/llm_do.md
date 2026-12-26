# One-shot LLM Calls

Make direct LLM calls with optional structured output. Supports OpenAI, Google Gemini, and Anthropic models through a unified interface.

## Quick Start

```python
from connectonion import llm_do

# Default: co/gemini-3.6-flash (managed key, no setup needed), or the
# Codex or Claude Code you run this from, on your own plan there
answer = llm_do("What's 2+2?")  
print(answer)  # "4"

# Codex or Claude Code on this machine, by name
answer = llm_do("What's 2+2?", model="codex")

# Google Gemini (your own key)
answer = llm_do("What's 2+2?", model="gemini-3.6-flash")

# Anthropic Claude
answer = llm_do("What's 2+2?", model="claude-haiku-4-5")
```

That's it! One function for any LLM task across multiple providers.

## With Structured Output

```python
from pydantic import BaseModel

class Analysis(BaseModel):
    sentiment: str
    confidence: float
    keywords: list[str]

result = llm_do(
    "I absolutely love this product! Best purchase ever!",
    output=Analysis
)
print(result.sentiment)    # "positive"
print(result.confidence)   # 0.98
print(result.keywords)     # ["love", "best", "ever"]
```

## Real Examples

### Extract Data from Text

```python
class Invoice(BaseModel):
    invoice_number: str
    total_amount: float
    due_date: str

invoice_text = """
Invoice #INV-2024-001
Total: $1,234.56
Due: January 15, 2024
"""

invoice = llm_do(invoice_text, output=Invoice)
print(invoice.total_amount)  # 1234.56
```

### Use Custom Prompts

```python
# With prompt file
summary = llm_do(
    long_article,
    system_prompt="prompts/summarizer.md"  # Loads from file
)

# With inline prompt
translation = llm_do(
    "Hello world",
    system_prompt="You are a translator. Translate to Spanish only."
)
print(translation)  # "Hola mundo"
```

### Quick Analysis Tool

```python
def analyze_feedback(text: str) -> str:
    """Analyze customer feedback with structured output."""
    
    class FeedbackAnalysis(BaseModel):
        category: str  # bug, feature, praise, complaint
        priority: str  # high, medium, low
        summary: str
        action_required: bool
    
    analysis = llm_do(text, output=FeedbackAnalysis)
    
    if analysis.action_required:
        return f"🚨 {analysis.priority.upper()}: {analysis.summary}"
    return f"📝 {analysis.category}: {analysis.summary}"

# Use in an agent
from connectonion import Agent
agent = Agent("support", tools=[analyze_feedback])
```

## Advanced Usage

```python
result = llm_do(
    input="Your text here",
    output=YourModel,              # Optional: Pydantic model for structure
    system_prompt="instructions", # Optional: String or file path
    model="gpt-4o-mini",          # Optional: OpenAI, Gemini, Claude models
    temperature=0.7,               # Optional: Default is 0.1 (consistent)
)
```

### Supported Models

```python
# OpenAI models (via managed keys)
llm_do("Hello", model="co/gpt-5")
llm_do("Hello", model="co/o4-mini")

# Google Gemini models (via managed keys)
llm_do("Hello", model="co/gemini-3.6-flash")
llm_do("Hello", model="co/gemini-3.7-flash")  # Explicit rollback

# Anthropic Claude models (via managed keys)
llm_do("Hello", model="co/claude-sonnet-4")
```

### Structured Output Model Compatibility

When using `output=` with Pydantic models, note these compatibility differences:

| Provider | Structured Output Support |
|----------|--------------------------|
| **OpenAI** | All models |
| **Google Gemini** | All models |
| **Anthropic Claude** | Only 4.5/4.1 series (claude-sonnet-4-5, claude-opus-4-5, claude-opus-4-1, claude-haiku-4-5) |

```python
from pydantic import BaseModel

class Answer(BaseModel):
    result: int

# Works with all providers
llm_do("What is 2+2?", output=Answer, model="co/o4-mini")      # ✅
llm_do("What is 2+2?", output=Answer, model="co/gemini-3.6-flash") # ✅
llm_do("What is 2+2?", output=Answer, model="claude-sonnet-4-5") # ✅ your own key

# Legacy Claude models do NOT support structured output
# llm_do("What is 2+2?", output=Answer, model="co/claude-sonnet-4") # ❌
```

## Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `input` | str | required | The input text/question |
| `output` | BaseModel | None | Pydantic model for structured output |
| `system_prompt` | str\|Path | None | System prompt (string or file path) |
| `model` | str | "co/gemini-3.8-flash" | Model to use (supports OpenAI, Gemini, Claude) |
| `temperature` | float | 0.1 | Randomness (0=deterministic, 2=creative) |
| `llm` | LLM | None | Call this LLM instance instead of building one from `model` — e.g. `agent.llm`, so a plugin or tool spends the provider, key and endpoint its agent was configured with |

### Inside an agent run

An `llm_do` made while `agent.input()` is running — from a plugin, an event
handler or a tool — is counted on that agent: its cost is added to
`agent.total_cost` (which is also the Control Center's budget cap) and it is
recorded in the trace as an `llm_result` with `"source": "llm_do"`, so the
turn's usage includes it. Outside a run nothing is recorded anywhere.

## What You Get

- ✅ **One-shot execution** - Single LLM round, no loops
- ✅ **Type safety** - Full IDE autocomplete with Pydantic
- ✅ **Flexible prompts** - Inline strings or external files
- ✅ **Smart defaults** - Fast model, low temperature
- ✅ **Clean errors** - Clear messages when things go wrong

## Common Patterns

### Data Extraction
```python
class Person(BaseModel):
    name: str
    age: int
    occupation: str

person = llm_do("John Doe, 30, software engineer", output=Person)
```

### Quick Decisions
```python
is_urgent = llm_do("Customer says: My server is down!") 
if "urgent" in is_urgent.lower():
    escalate()
```

### Format Conversion
```python
class JSONData(BaseModel):
    data: dict

json_result = llm_do("Convert to JSON: name=John age=30", output=JSONData)
print(json_result.data)  # {"name": "John", "age": 30}
```

### Validation
```python
def validate_input(user_text: str) -> bool:
    result = llm_do(
        f"Is this valid SQL? Reply yes/no only: {user_text}",
        temperature=0  # Maximum consistency
    )
    return result.strip().lower() == "yes"
```

## Tips

1. **Use low temperature (0-0.3) for consistent results**
2. **Provide examples in your prompt for better accuracy**
3. **Use Pydantic models for anything structured**
4. **Cache prompts in files for reusability**

## Comparison with Agent

| Feature | `llm_do()` | `Agent()` |
|---------|---------|-----------|
| Purpose | One-shot calls | Multi-step workflows |
| Tools | No | Yes |
| Iterations | Always 1 | Up to max_iterations |
| State | Stateless | Maintains history |
| Best for | Quick tasks | Complex automation |

```python
# Use llm_do() for simple tasks
answer = llm_do("What's the capital of France?")

# Use Agent for multi-step workflows
agent = Agent("assistant", tools=[search, calculate])
result = agent.input("Find the population and calculate density")
```

## Error Handling

```python
from connectonion import llm_do
from pydantic import ValidationError

try:
    result = llm_do("Analyze this", output=ComplexModel)
except ValidationError as e:
    print(f"Output didn't match model: {e}")
except Exception as e:
    print(f"LLM call failed: {e}")
```

A response the provider cut off at its output limit raises
`TruncatedResponseError` (from `connectonion.core.exceptions`) rather than
returning half an answer. `error.usage` is what the cut-off call cost and
`error.content` is the partial text, if any; ask for less, split the task, or
raise `max_tokens`.

A rejected key raises `LLMAuthenticationError` (from
`connectonion.core.exceptions`). With a managed `co/` model the message says
whose key it was: "Your OpenOnion API key was rejected" means the key you
passed or `OPENONION_API_KEY` is wrong or expired — run `co auth`. Only when
OpenOnion's own upstream provider key fails does it say "service-side
configuration problem", and then retrying later is the right move.

## Next Steps

- Learn about [Agents](agent.md) for multi-step workflows
- Explore [Tools](tools.md) for extending agents
- See [xray](../debug/xray.md) for debugging

## Codex or Claude Code as the model

Run a script from Codex or Claude Code and an `llm_do` that names no model asks
that same agent, on your own sign-in there. You can also name one, from any
terminal, and add a model of theirs after a slash:

```python
llm_do("Summarize this log")                                  # the agent running this script
llm_do("Is this page clear?", output=Verdict, model="codex")  # Codex, whoever runs it
llm_do("Summarize this log", model="claude-code/opus")
```

Which model answers when you name none:

| Where the call runs | Who answers |
|---|---|
| A shell opened by Codex or Claude Code, signed in there | that agent |
| The same, with `api_key`, `base_url`, `temperature` or any other option | `co/gemini-3.6-flash`; the agents take none of these |
| A tool or plugin of a running `Agent`, hosted ones included | `co/gemini-3.6-flash`; pass `llm=agent.llm` for the agent's own model |
| Anywhere else: your terminal, a server, CI | `co/gemini-3.6-flash` |

An agent whose command (`codex`, `claude`) is not installed or not signed in
counts as "anywhere else". When one of them was opened from the other, the
closer one answers.

The question goes through `codex exec` or `claude -p`, one new process each
time, so it takes seconds longer than an API call. A loop over many inputs is
faster with a named API model. It is one text question, with or without
`output`: no `api_key`, `temperature` or `max_tokens`, and it cannot be the
model of an `Agent` with tools.

If the agent fails (your plan's limit, a named tool that is missing or signed
out), the call raises `LocalAgentError` with what to do next. It never moves on
to a paid model by itself. Codex's sandbox has no network, so there the error
asks you to run the command again outside it.

Your sign-in there pays, usually a plan, and not ConnectOnion credits. `ANTHROPIC_API_KEY` is kept from
Claude Code, so it uses its sign-in. Claude Code reports what each answer would
cost at API prices, and inside a running `Agent` that figure is added to
`agent.total_cost`; on a plan it is an estimate, not a charge. Codex reports no
price, so nothing is added for it.

## Local models (planned 1.8.6)

Use `model="ollama/<model>:<tag>"` without cloud keys, or pass `base_url` with
an arbitrary model ID for an OpenAI-compatible endpoint. See
[Local models](local-models.md) for setup, structured notes and runtime limits.

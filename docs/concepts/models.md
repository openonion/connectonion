# Models

ConnectOnion supports the latest models from OpenAI, Google Gemini, and Anthropic Claude. Get started in 60 seconds with managed keys, or bring your own API keys.

## Quick Start (60 Seconds)

**Easiest Way: Use Managed Keys** - No API key setup required!

```bash
# Authenticate once (includes 100K free tokens)
co auth
```

```python
from connectonion import Agent

# Add co/ prefix - that's it!
agent = Agent("assistant", model="co/gpt-5")
response = agent.input("Hello!")
```

⭐ **Bonus**: [Star our repo](https://github.com/openonion/connectonion) for +100K tokens!

**Alternative: Bring Your Own Keys**

```bash
# Set your API key
export OPENAI_API_KEY="sk-..."
```

```python
from connectonion import Agent

# Use model names directly
agent = Agent("assistant", model="gpt-5")
response = agent.input("Hello!")
```

## The default model

The default is `co/gemini-3.6-flash`, routed through the managed gateway
without exposing Google's key to the client. Out of credits? `co status` says
how to keep going for free: `co/gemma`, Google's Gemma on ConnectOnion's GPU
(4,096-token context, one shared inference slot), or a local model as
`ollama/<model>`. The free `co/llama` works the same way. Select
`gemini-3.6-flash` to use your own `GEMINI_API_KEY`, or explicitly choose an
OpenAI, Anthropic, or older Gemini model. Provider failures do not silently
move a request to another model.

`llm_do` differs in one case: run from Codex or Claude Code without a model, it
asks that agent on your own sign-in. See
[Codex or Claude Code as the model](llm_do.md#codex-or-claude-code-as-the-model).

## Available Models

Every model below works with your own API key. Managed keys (`co/` prefix) route
exactly the models in `connectonion/core/usage.py`: free on every account,
`co/gemini-3.6-flash` (default), `co/gemini-3.8-flash` (rollback), `co/gemini-4-hydrogen`,
`co/llama`, `co/gemma`, `co/gemini-3.7-flash`, `co/gemini-3.5-flash`,
`co/gemini-2.5-pro` and `co/gemini-2.5-flash`; paid, once the account has credits, `co/gpt-5`,
`co/o4-mini` and `co/claude-sonnet-4`. Those are marked `# Managed` below.

The default is `co/gemini-3.6-flash` ($1.50 / $7.50), since 2026-12-25. The
rollback is `co/gemini-3.8-flash` ($0.75 / $3.75 until 2027-01-01).

Gemini 4 has three models and no Flash, and you reach them by naming them.
`co/gemini-4-hydrogen`, the default until 2026-12-25, is the everyday one at
$1.50 / $7.50. `co/gemini-4-carbon` is the most capable and `co/gemini-4-argon`
spends fewer thinking tokens per turn; both cost $2.00 / $10.00 until they
double on 2026-12-01.

### OpenAI Models

#### GPT-5 Series
```python
# Best model for coding and agentic tasks across domains
agent = Agent("assistant", model="co/gpt-5")        # Managed
agent = Agent("assistant", model="gpt-5")           # Your key

# Faster, cost-efficient version for well-defined tasks
agent = Agent("assistant", model="gpt-5-mini")      # Your key

# Fastest, most cost-efficient version
agent = Agent("assistant", model="gpt-5-nano")      # Your key
```

#### GPT-4o Series (Previous Generation)
```python
# Multimodal model with vision capabilities
agent = Agent("assistant", model="gpt-4o")          # Your key

# Affordable small model
agent = Agent("assistant", model="gpt-4o-mini")     # Your key
```

#### o4-mini Reasoning Model
```python
# OpenAI's newest reasoning model
agent = Agent("assistant", model="co/o4-mini")      # Managed
agent = Agent("assistant", model="o4-mini")         # Your key
```

OpenAI's reasoning models (the o-series and the gpt-5 family, but not
`gpt-5-chat-latest`) accept only their default temperature and answer any other
value with an error. ConnectOnion leaves `temperature` out of requests to these
models, directly, through OpenRouter (`openrouter/openai/o4-mini`) and on
managed keys, so a plugin or `llm_do(..., temperature=0)` call that pins one for
other models still works here. Every other model gets the temperature it was
given.

### Google Gemini Models

#### Gemini 3 (Newest - State-of-the-Art Reasoning)
```python
# Newest Flash workhorse - frontier intelligence built for speed (the default)
agent = Agent("assistant", model="co/gemini-3.6-flash")  # Managed
agent = Agent("assistant", model="gemini-3.6-flash")     # Your key

# Image generation model with grounded generation
agent = Agent("assistant", model="gemini-3-pro-image-preview")     # Your key
```

Image models answer with pictures. With your own key, `gemini-3-pro-image-preview`
and `gemini-2.5-flash-image` go through Google's images API, and the result is on
`response.images` (from `create_llm(...).complete`) or `agent.last_images` as
data URLs. The managed `co/` route has not been shown to return images, so treat
`co/` image models as text-only for now. See
[generate_image](../useful_tools/generate_image.md) for the one-line version and
its limits.

Gemini 3.8 Flash supports function calling, structured output, and
`reasoning_effort="low"`, `"medium"`, or `"high"`. Google's 3.8 migration
guidance deprecates `temperature`, `top_p`, `top_k`, and `candidate_count`, so
ConnectOnion removes those fields before sending a 3.8 request. Use
`reasoning_effort` instead of `thinking_budget`; unsupported reasoning values
fail locally with an actionable error. ConnectOnion's Agent API remains
synchronous, so `stream` and `stream_options` are ignored at this boundary even
though Google's raw OpenAI-compatible endpoint supports streaming.

The managed `co/` route and direct-key route both use Google's documented
[OpenAI compatibility endpoint](https://ai.google.dev/gemini-api/docs/openai).
The [Gemini 3.8 Flash model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash)
is the source for the context and capability values below.

#### Gemini 2.5 (Previous generation)
```python
# Ultra fast, cheapest Gemini option
agent = Agent("assistant", model="gemini-2.5-flash-lite")     # Your key
```

#### Gemini 2.0
```python
# Previous gen workhorse
agent = Agent("assistant", model="gemini-2.0-flash")     # Your key

# Previous gen lite version
agent = Agent("assistant", model="gemini-2.0-flash-lite")     # Your key
```

### Anthropic Claude Models

#### Claude 4.5 Series (Latest)
```python
# Claude Opus 4.5 - Most capable model
agent = Agent("assistant", model="claude-opus-4-5")       # Your key

# Claude Sonnet 4.5 - Best balance of intelligence and speed
agent = Agent("assistant", model="claude-sonnet-4-5")     # Your key

# Claude Haiku 4.5 - Fastest with near-frontier intelligence
agent = Agent("assistant", model="claude-haiku-4-5")      # Your key
```

#### Claude 4 Series (Previous Generation)
```python
# Claude Opus 4.1 - Specialized reasoning
agent = Agent("assistant", model="claude-opus-4-1")       # Your key

# Claude Sonnet 4 - Balanced performance
agent = Agent("assistant", model="co/claude-sonnet-4")    # Managed
agent = Agent("assistant", model="claude-sonnet-4")       # Your key

# Claude Opus 4 - Legacy version
agent = Agent("assistant", model="claude-opus-4")         # Your key
```

### Mistral AI Models

#### Mistral Latest
```python
# Mistral Large - Most capable Mistral model
agent = Agent("assistant", model="mistral/mistral-large-latest")

# Mistral Small - Balanced performance and efficiency
agent = Agent("assistant", model="mistral/mistral-small-latest")

# Mistral Medium - Mid-tier performance
agent = Agent("assistant", model="mistral/mistral-medium-latest")
```

**Note:** Mistral models require your own API key (`MISTRAL_API_KEY`). Managed keys (`co/` prefix) are not yet available for Mistral.

## Model Capabilities Comparison

### Latest Flagship Models

| Model | Provider | Key Strengths | Multimodal |
|-------|----------|---------------|------------|
| gpt-5 | OpenAI | Best for coding and agentic tasks | ✅ |
| gemini-4-carbon | Google | Most capable Gemini 4; Pro-tier price, not the default | ✅ |
| gemini-4-argon | Google | Gemini 4 reasoning with fewer thinking tokens; Pro-tier price, not the default | ✅ |
| gemini-4-hydrogen | Google | Everyday Gemini 4 for coding and agents (the default until 2026-12-25) | ✅ |
| gemini-3.8-flash | Google | Selectable rollback model | ✅ |
| co/gemma | ConnectOnion GPU | Free text and tool calling; the zero-balance tip | No |
| co/llama | ConnectOnion GPU | Free text and tool calling | No |
| gemini-3.7-flash | Google | Older fast Gemini | ✅ |
| gemini-3.6-flash | Google | Default model; fast, everyday Gemini for agents | ✅ |
| gemini-2.5-pro | Google | Strong multimodal model for agents | ✅ |
| claude-sonnet-4-5 | Anthropic | Best balance of intelligence and speed | ✅ |
| mistral-large-latest | Mistral | High performance European model | ✅ |

### Context Windows

| Model | Context Window |
|-------|---------------|
| **ConnectOnion GPU** | |
| co/gemma | 4,096 tokens |
| co/llama | 4,096 tokens |
| **OpenAI** | |
| gpt-5 | 200K tokens |
| gpt-5-mini | 200K tokens |
| gpt-5-nano | 128K tokens |
| gpt-4o | 128K tokens |
| o4-mini | 128K tokens |
| **Google** | |
| gemini-4-carbon | 1,048,576 input tokens; 32,768 output tokens |
| gemini-4-argon | 1,048,576 input tokens; 32,768 output tokens |
| gemini-4-hydrogen | 1,048,576 input tokens; 65,536 output tokens |
| gemini-3.8-flash | 1,048,576 input tokens; 65,536 output tokens |
| gemini-3.7-flash | 1M tokens |
| gemini-3.6-flash | 1M tokens |
| gemini-2.5-pro | 1M tokens |
| gemini-3.5-flash | 1M tokens |
| gemini-2.5-flash | 1M tokens |
| **Anthropic** | |
| claude-opus-4-5 | 200K tokens |
| claude-sonnet-4-5 | 200K tokens |
| claude-haiku-4-5 | 200K tokens |

## Pricing (Managed Keys)

`co/gemma` and `co/llama` cost $0 in credits and stay usable at a zero balance;
`co status` names them then. The shared GPU currently handles one request at a
time and caps each answer at 1,024 tokens. For no account at all, run a model
locally with Ollama: `Agent("name", model="ollama/llama3.2")`.

All prices are **per 1M tokens** and match official provider pricing:

### OpenAI Models

| Model | Input | Output | Notes |
|-------|-------|--------|-------|
| gpt-5 | $1.25 | $10.00 | Best overall |
| gpt-5-mini | $0.25 | $2.00 | Fast, cost-effective |
| gpt-5-nano | $0.05 | $0.40 | Cheapest OpenAI |
| gpt-4o | $2.50 | $10.00 | Previous gen flagship |
| gpt-4o-mini | $0.15 | $0.60 | Most cost-effective |
| o4-mini | $1.10 | $4.40 | Reasoning model |

### Google Gemini Models

| Model | Input | Output | Notes |
|-------|-------|--------|-------|
| gemini-4-carbon | $2.00 | $10.00 | Most capable Gemini 4. Doubles to $4.00 / $20.00 on 2026-12-01 |
| gemini-4-argon | $2.00 | $10.00 | Gemini 4 reasoning. Doubles to $4.00 / $20.00 on 2026-12-01 |
| gemini-4-hydrogen | $1.50 | $7.50 | Everyday Gemini 4, no announced change |
| gemini-3.8-flash | $0.75 | $3.75 | Selectable rollback model - promotional pricing through 2026-12-31 |
| gemini-3.7-flash | $0.75 | $3.75 | Older fast Gemini with the same promotional rates |
| gemini-3.6-flash | $1.50 | $7.50 | **Default model** - fast, everyday Gemini |
| gemini-3.5-flash | $1.50 | $9.00 | Previous fast Gemini |
| gemini-3-pro-image-preview | $2.00 | $0.134 | Image generation |
| gemini-2.5-pro | $1.25 | $10.00 | Strong multimodal model for agents |
| gemini-2.5-flash | $0.15 | $0.60 | Best price-performance |
| gemini-2.5-flash-lite | $0.10 | $0.40 | Ultra fast, cheapest |
| gemini-2.0-flash | $0.10 | $0.40 | Previous gen |
| gemini-2.0-flash-lite | $0.075 | $0.30 | Previous gen lite |

### Anthropic Claude Models

| Model | Input | Output | Notes |
|-------|-------|--------|-------|
| claude-opus-4-5 | $5.00 | $25.00 | Most capable |
| claude-sonnet-4-5 | $3.00 | $15.00 | Best intelligence/speed balance |
| claude-haiku-4-5 | $1.00 | $5.00 | Fastest Claude |
| claude-opus-4-1 | $15.00 | $75.00 | Specialized reasoning |
| claude-sonnet-4 | $3.00 | $15.00 | Previous gen |
| claude-opus-4 | $15.00 | $75.00 | Previous gen |

> **Note:** Prices above are provider list prices. ConnectOnion's built-in cost tracking (`agent.total_cost`) covers the models registered in its pricing table; models not in the table fall back to a default estimate of $1/M input and $3/M output.

### Cost Estimation Examples

```python
# Typical conversation (~1000 input, ~500 output tokens)
# gpt-5:           $0.00125 + $0.005 = $0.00625 (~$6.25 per 1000 requests)
# gemini-3.8-flash: $0.00075 + $0.001875 = $0.002625 (~$2.63 per 1000 requests)
# claude-sonnet-4-5: $0.003 + $0.0075 = $0.0105 (~$10.50 per 1000 requests)

# With 100K free tokens, you can make approximately:
# - 66 requests with gpt-5 (1500 tokens each)
# - 66 requests with gemini-3.8-flash
# - 66 requests with claude-sonnet-4-5
```

### Structured Output Support

Structured outputs (`llm_do` with Pydantic models) work with most models, but with some limitations:

| Provider | Models with Structured Output | Notes |
|----------|------------------------------|-------|
| **OpenAI** | All models | Full support |
| **Google Gemini** | All models | Full support via OpenAI-compatible API |
| **Anthropic Claude** | claude-sonnet-4-5, claude-opus-4-5, claude-opus-4-1, claude-haiku-4-5 | Uses native structured outputs (Dec 2025) |

**Note:** Legacy Claude models (claude-sonnet-4, claude-opus-4) do NOT support structured outputs. Use Claude 4.5 or 4.1 series for structured output tasks.

```python
from connectonion import llm_do
from pydantic import BaseModel

class Result(BaseModel):
    answer: int
    explanation: str

# Works with all OpenAI and Gemini models
result = llm_do("What is 2+2?", output=Result, model="co/o4-mini")
result = llm_do("What is 2+2?", output=Result, model="co/gemini-3.6-flash")

# Works with Claude 4.5/4.1 models only
result = llm_do("What is 2+2?", output=Result, model="claude-sonnet-4-5")  # ✅ your own key
result = llm_do("What is 2+2?", output=Result, model="claude-haiku-4-5")   # ✅ your own key
# result = llm_do("What is 2+2?", output=Result, model="co/claude-sonnet-4") # ❌ Not supported
```

### Tool Use Support

All models support function calling / tool use:

```python
def search(query: str) -> str:
    """Search for information."""
    return f"Results for {query}"

def calculate(expression: str) -> float:
    """Calculate mathematical expressions."""
    return eval(expression)

# Same tools work with all providers
tools = [search, calculate]

agent_openai = Agent("assistant", model="gpt-5", tools=tools)
agent_google = Agent("assistant", model="gemini-3.6-flash", tools=tools)
agent_claude = Agent("assistant", model="claude-sonnet-4-5", tools=tools)
```

## Two Ways to Use Models

### Option 1: Managed Keys (Recommended for Getting Started)

No API key setup required - authenticate once and start using all models:

```bash
# One-time authentication
co auth
```

```python
from connectonion import Agent

# Use any model with co/ prefix
agent = Agent("assistant", model="co/gpt-5")
agent = Agent("assistant", model="co/gemini-3.6-flash")
agent = Agent("assistant", model="co/claude-sonnet-4")
```

**Includes:**
- 100K free tokens to start
- Access to all providers (OpenAI, Google, Anthropic, Groq, Grok, OpenRouter)
- No API key management needed
- ⭐ Bonus: [Star our repo](https://github.com/openonion/connectonion) for +100K tokens

**Note:** Mistral AI models require your own API key and are not available through managed keys.

**When to use:**
- Getting started with ConnectOnion
- Prototyping and testing different models
- Learning AI agent development
- Small projects and experiments

See [Authentication docs](../integrations/auth.md) for more details.

### Option 2: Bring Your Own API Keys

For production use or high-volume applications, use your own API keys for direct billing:

```bash
# OpenAI
export OPENAI_API_KEY="sk-..."

# Google Gemini (recommended - matches Google's official SDK)
export GEMINI_API_KEY="AIza..."
# Note: GOOGLE_API_KEY also works but GEMINI_API_KEY is preferred

# Anthropic
export ANTHROPIC_API_KEY="sk-ant-..."

# Groq (use groq/ model prefix)
export GROQ_API_KEY="gsk_..."

# OpenRouter (use openrouter/ model prefix)
export OPENROUTER_API_KEY="sk-or-..."
# Optional but recommended for OpenRouter app attribution
export OPENROUTER_HTTP_REFERER="https://your-app.example"
export OPENROUTER_X_TITLE="Your App Name"

# xAI Grok (use grok/ model prefix)
export XAI_API_KEY="xai-..."

# Mistral AI (use mistral/ model prefix)
export MISTRAL_API_KEY="..."
```

```python
from connectonion import Agent

# Use models without co/ prefix
agent = Agent("assistant", model="gpt-5")
agent = Agent("assistant", model="gemini-3.6-flash")
agent = Agent("assistant", model="claude-opus-4.1")
agent = Agent("assistant", model="groq/llama-3.3-70b-versatile")
agent = Agent("assistant", model="openrouter/openai/gpt-4o-mini")
agent = Agent("assistant", model="grok/grok-4")
agent = Agent("assistant", model="mistral/mistral-large-latest")
```

### OpenRouter and Grok notes

**OpenRouter (`openrouter/...`)**
- Prefix model names with `openrouter/` (for example: `openrouter/openai/gpt-4o-mini`).
- Set `OPENROUTER_API_KEY`.
- Optional (recommended): set `OPENROUTER_HTTP_REFERER` and `OPENROUTER_X_TITLE` for request attribution headers.
- OpenRouter is treated as an OpenAI-compatible provider in ConnectOnion.

**xAI Grok (`grok/...`)**
- Prefix model names with `grok/` (for example: `grok/grok-4`).
- Set `XAI_API_KEY`.
- Grok is treated as an OpenAI-compatible provider in ConnectOnion.

**Mistral AI (`mistral/...`)**
- Prefix model names with `mistral/` (for example: `mistral/mistral-large-latest`).
- Set `MISTRAL_API_KEY`.
- Mistral is treated as an OpenAI-compatible provider in ConnectOnion.

**Important:** For Gemini models, use `GEMINI_API_KEY` as recommended by [Google's official documentation](https://ai.google.dev/gemini-api/docs/api-key). While `GOOGLE_API_KEY` is supported for backward compatibility, `GEMINI_API_KEY` is the standard used by Google's Python SDK and most tools in the ecosystem.

**When to use:**
- Production deployments
- High-volume usage
- Direct billing relationships with providers
- Existing API key infrastructure

## Model Selection Guide

### By Use Case

**Best Overall Performance**
```python
# Top tier models from each provider
agent = Agent("assistant", model="gpt-5")             # OpenAI flagship
agent = Agent("assistant", model="gemini-3.6-flash")  # Google default
agent = Agent("assistant", model="claude-sonnet-4-5") # Anthropic flagship
```

**Code Generation**
```python
# GPT-5 excels at coding and agentic tasks
agent = Agent("coder", model="gpt-5")

# Alternative: Claude Sonnet 4.5
agent = Agent("coder", model="claude-sonnet-4-5")
```

**Fast Responses**
```python
# Fastest options from each provider
agent = Agent("quick", model="gpt-5-nano")       # OpenAI fastest
agent = Agent("quick", model="gemini-3.6-flash") # Google fast
agent = Agent("quick", model="claude-haiku-4-5") # Anthropic fast
```

**Cost-Optimized**
```python
# Most cost-efficient options
agent = Agent("budget", model="gpt-5-nano")       # OpenAI cheapest
agent = Agent("budget", model="gemini-2.5-flash-lite") # Google cheapest
```

**Long Context (>200K tokens)**
```python
# Models with longest context windows
agent = Agent("reader", model="gemini-3.6-flash")      # 1M tokens
```

**Multimodal (Images, Audio, Video)**
```python
# Gemini Flash models are fully multimodal
agent = Agent("multimodal", model="gemini-3.6-flash")  # Audio, video, images, PDF

# Alternatives
agent = Agent("multimodal", model="gpt-5")           # Images, text
agent = Agent("multimodal", model="claude-opus-4.1") # Images, text
```

## Usage Examples

### Basic Usage

```python
from connectonion import Agent

# With managed keys (easiest)
agent_openai = Agent("assistant", model="co/gpt-5")
agent_google = Agent("assistant", model="co/gemini-3.6-flash")
agent_claude = Agent("assistant", model="co/claude-sonnet-4")

# OR with your own API keys
agent_openai = Agent("assistant", model="gpt-5")
agent_google = Agent("assistant", model="gemini-3.6-flash")
agent_claude = Agent("assistant", model="claude-opus-4.1")

# Same interface for all
response = agent_openai.input("Explain quantum computing")
response = agent_google.input("Explain quantum computing")
response = agent_claude.input("Explain quantum computing")
```

### Model Comparison

```python
# Compare responses from top models (using managed keys)
models = ["co/gpt-5", "co/gemini-3.8-flash", "co/claude-sonnet-4"]
prompt = "Write a Python implementation of binary search"

for model in models:
    agent = Agent(f"compare_{model}", model=model)
    print(f"\n{model}:")
    print(agent.input(prompt))
```

### Smart Model Selection

```python
def select_model(task_type: str, speed_priority: bool = False) -> str:
    """Select optimal model based on requirements."""
    
    if speed_priority:
        # Fast models
        return {
            "code": "gpt-5-mini",
            "chat": "gpt-5-nano",
            "analysis": "gemini-3.8-flash",
            "creative": "claude-haiku-4-5"
        }.get(task_type, "gpt-5-nano")
    else:
        # Best quality models
        return {
            "code": "gpt-5",
            "reasoning": "gemini-3.8-flash",
            "analysis": "claude-opus-4.1",
            "multimodal": "gemini-3.8-flash"
        }.get(task_type, "gpt-5")

# Use appropriate model
model = select_model("code", speed_priority=False)
agent = Agent("coder", model=model)
```

### Fallback Chain

```python
import os

def create_agent_with_fallback(name: str):
    """Try multiple models if one fails."""
    
    # Priority order
    model_chain = [
        "gpt-5",              # Best overall
        "claude-sonnet-4-5",  # Strong alternative
        "gemini-3.8-flash",   # Multimodal option
        "gpt-5-mini",         # Faster fallback
        "gpt-4o"              # Legacy fallback
    ]
    
    for model in model_chain:
        try:
            # Check if API key exists for provider
            if model.startswith("gpt") and not os.getenv("OPENAI_API_KEY"):
                continue
            if model.startswith("claude") and not os.getenv("ANTHROPIC_API_KEY"):
                continue
            if model.startswith("gemini") and not os.getenv("GEMINI_API_KEY"):
                continue
                
            return Agent(name, model=model)
        except Exception as e:
            print(f"Failed with {model}: {e}")
            continue
    
    raise Exception("No models available. Please set at least one API key.")

# Will use best available model
agent = create_agent_with_fallback("assistant")
```

### Using with Tools

```python
def analyze_data(data: str) -> str:
    """Analyze provided data."""
    return f"Analysis of: {data}"

def generate_report(analysis: str) -> str:
    """Generate a report from analysis."""
    return f"Report: {analysis}"

# Tools work identically across all models
tools = [analyze_data, generate_report]

# High-performance agent
agent_performance = Agent("analyst", 
                          model="gpt-5",
                          tools=tools)

# Cost-optimized agent
agent_budget = Agent("analyst_budget",
                    model="gpt-5-nano", 
                    tools=tools)

# Both can use the same tools
result1 = agent_performance.input("Analyze sales data and generate report")
result2 = agent_budget.input("Analyze sales data and generate report")
```

## Error Handling

```python
from connectonion import Agent
import time

def create_robust_agent(name: str, model: str, max_retries: int = 3):
    """Create agent with automatic error handling."""
    
    for attempt in range(max_retries):
        try:
            agent = Agent(name, model=model)
            # Test the agent works
            agent.input("test")
            return agent
            
        except Exception as e:
            error = str(e).lower()
            
            if "api key" in error:
                raise ValueError(f"Missing API key for {model}. "
                               f"Please set the appropriate environment variable.")
            
            if "rate limit" in error:
                wait = 2 ** attempt
                print(f"Rate limited. Waiting {wait}s...")
                time.sleep(wait)
                continue
            
            if "model not found" in error:
                # Try alternative model
                alternatives = {
                    "gpt-5": "gpt-5-mini",
                    "gemini-3.8-flash": "gemini-3.7-flash",
                    "claude-sonnet-4-5": "claude-sonnet-4"
                }
                alt_model = alternatives.get(model)
                if alt_model and attempt == 0:
                    print(f"Model {model} not available, trying {alt_model}")
                    model = alt_model
                    continue
                    
            if attempt < max_retries - 1:
                print(f"Attempt {attempt + 1} failed: {e}")
                continue
            else:
                raise
    
    raise Exception(f"Failed to create agent with {model}")

# Usage
agent = create_robust_agent("assistant", "gpt-5")
```

## Migration Guide

### From Single Model to Multi-Model

**Before (ConnectOnion 0.0.1)**
```python
# Only OpenAI GPT models supported
agent = Agent("assistant", model="gpt-4o-mini")
```

**After (ConnectOnion 0.0.2)**
```python
# Any provider, any model
agent = Agent("assistant", model="gpt-5")
agent = Agent("assistant", model="gemini-3.6-flash")
agent = Agent("assistant", model="claude-sonnet-4-5")
```

### From Direct SDK Usage

**Before (Using provider SDKs)**
```python
# Different code for each provider
import openai
client = openai.OpenAI()
response = client.chat.completions.create(model="gpt-4", ...)

import anthropic
client = anthropic.Anthropic()
response = client.messages.create(model="claude-3", ...)
```

**After (Unified with ConnectOnion)**
```python
# Same interface for all providers
agent = Agent("assistant", model="gpt-5")
response = agent.input(prompt)

agent = Agent("assistant", model="claude-sonnet-4-5")
response = agent.input(prompt)
```


## See Also

- [Getting Started](../quickstart.md) - Get started with ConnectOnion
- [Authentication](../integrations/auth.md) - Using managed keys
- [Tools](tools.md) - Using tools with models

## Local and custom endpoints (planned 1.8.6)

`Agent("local", model="ollama/qwen3.5:2b")` uses a local Ollama daemon.
An explicit `base_url` supports arbitrary model IDs through Chat Completions.
See [Local models](local-models.md) for configuration and compatibility limits.

# image_result_formatter

Automatically formats base64 image results for vision models.

## Quick Start

```python
from connectonion import Agent
from connectonion.useful_plugins import image_result_formatter

agent = Agent("assistant", tools=[take_screenshot], plugins=[image_result_formatter])

agent.input("Take a screenshot and describe what you see")
# 🖼️  Formatted 'take_screenshot' result as image
# Agent can now see and analyze the image visually
```

## How It Works

When a tool returns base64 encoded image data:

1. Strictly decodes the candidate and verifies a complete PNG, JPEG, GIF, or
   WebP file. Truncated data URLs copied from DOM output and arbitrary
   base64-looking text remain ordinary tool text.
2. Uploads the bytes to oo-api and keeps only a short `/img` URL in the message history, so screenshots never bloat the replayed context (requires `OPENONION_API_KEY`, set up by `co init`)
3. Converts to OpenAI vision format for LLM consumption
4. Sends the image URL to frontend via WebSocket (if hosted with `agent.io`)
5. Allows LLM to see image visually (not as text)

## Supported Formats

- PNG
- JPEG/JPG
- WebP
- GIF

## Detection Patterns

The plugin detects:

```python
# Data URL format
"data:image/png;base64,iVBORw0KGgo..."

# Plain base64 (defaults to PNG)
"iVBORw0KGgoAAAANSUhEUgAA..."
```

Detection is deliberately stricter than a base64-character regex. A candidate
must have valid padding, the declared format's file signature, and its complete
end marker before the plugin uploads anything. Network and HTTP upload failures
still fail loudly after a genuine image has been identified.

The backend accepts 500 MB of new images per account over 30 days. Once that is
used, the run goes on without images: the tool result keeps its text, including
the file's path, and says that the image is not shown.

## Events

| Handler | Event | Purpose |
|---------|-------|---------|
| `_format_image_result` | `after_tools` | Format base64 images after all tools complete |

Uses `after_tools` because it modifies messages (see [Event Lifecycle](README.md#why-this-matters)).

## Use Cases

- Screenshot tools (browser automation)
- Image generation tools (charts, QR codes, diagrams)
- Camera/webcam capture
- PDF to image conversion
- Any tool returning visual data

## Sending Images to the User

### Automatic (via Plugin)

The plugin automatically sends images to the frontend when tools return them:

```python
from connectonion import Agent
from connectonion.network import host
from connectonion.useful_plugins import image_result_formatter

def create_agent():
    return Agent("vision", tools=[take_screenshot], plugins=[image_result_formatter])

# Images from tools will be sent to oo-chat or SDK clients automatically
host(create_agent, port=8000, trust="open")
```

The plugin detects `agent.io` and sends the hosted `/img` URL via WebSocket for real-time display.

### Manual (Direct Send)

You can also send images directly from the agent to the user:

```python
from connectonion import Agent

def generate_chart(data: str, agent) -> str:
    """Generate a chart and send it to the user."""
    # Generate your image (e.g., using matplotlib, PIL, etc.)
    # Convert to base64 data URL
    image_data_url = f"data:image/png;base64,{base64_string}"

    # Send to user's frontend (if hosted)
    if agent.io:
        agent.io.send_image(image_data_url)

    return "Chart generated and sent to your screen!"

# Note: Tools need 'agent' parameter to access agent.io
agent = Agent("chart_bot", tools=[generate_chart])
```

**Key points:**
- Tools that need to send images should declare `agent` as a parameter
- The `agent` parameter is automatically injected by the tool executor
- Check `if agent.io` before calling `send_image()` (it's None in non-hosted mode)
- Images appear in real-time in O Chat and `@connectonion/react` frontends

## Customizing

Need to modify image_result_formatter's behavior? Copy the source to your project:

```bash
co copy image_result_formatter
```

Then import from your local copy:

```python
# from connectonion.useful_plugins import image_result_formatter  # Before
from plugins.image_result_formatter import image_result_formatter  # After
```

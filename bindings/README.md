# Sayanox Language Bindings

Use Sayanox Agent from Python, JavaScript/TypeScript, REST/cURL, or any language (including Sayanox, Rust, Go, Java, Kotlin, C++) via the stdio JSON-RPC bridge.

## 1. Python SDK (`bindings/sayanox`)

```python
import asyncio
from bindings.sayanox import SayanoxClient, sayanox_tool

@sayanox_tool(
    "greet",
    "Greet a user in Bengali",
    {
        "type": "object",
        "properties": {"who": {"type": "string"}},
        "required": ["who"],
    },
)
def greet(who: str) -> str:
    return f"নমস্কার, {who}!"

async def main():
    # In-process local mode
    client = SayanoxClient(config_path="config.yaml")
    client.register_tool(greet)
    reply = await client.chat("Say hello to Sayan")
    print(reply)

    # Or connect to a running server / Termux instance
    remote = SayanoxClient(base_url="http://127.0.0.1:8000")
    print(await remote.status())

asyncio.run(main())
```

## 2. JavaScript / TypeScript SDK (`bindings/js`)

```js
const { SayanoxAgentClient } = require("./bindings/js");

const client = new SayanoxAgentClient("http://127.0.0.1:8000");
const { reply } = await client.chat("আজকের তারিখ কী?");
console.log(reply);
```

## 3. Stdio JSON-RPC Bridge (Any Language / Sayanox Lang)

Start the bridge:

```bash
python main.py bridge
```

Send newline-delimited JSON on `stdin`, read responses on `stdout`:

```json
{"id": 1, "method": "tool.execute", "params": {"name": "calculator", "arguments": {"expression": "sqrt(144) + 8"}}}
{"id": 2, "method": "chat", "params": {"message": "Hello Sayanox!"}}
{"id": 3, "method": "team.run", "params": {"task": "Plan a local AI study guide", "mode": "sequential"}}
{"id": 4, "method": "memory.add_fact", "params": {"fact": "I live in West Bengal", "category": "location"}}
{"id": 5, "method": "memory.summarize", "params": {"prune": false}}
```

Available methods: `status`, `chat`, `team.run`, `tools.list`, `tool.execute`, `memory.facts`, `memory.add_fact`, `memory.search`, `memory.summarize`, `memory.clear`, `mcp.servers`, `voice.status`, `models.list`.

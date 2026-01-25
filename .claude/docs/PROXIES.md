# Proxy Architecture

H-Claude uses **proxy servers** to spawn CLI agents with real tool access. This enables cost optimization and model specialization.

---

## How It Works

```
HD (main Claude)
       │
       ▼
┌──────────────────┐
│ hc <model> "task"│  CLI command
└──────────────────┘
       │
       ▼
┌──────────────────┐     ┌──────────────────┐
│  HC-Flash:2412   │     │  Gemini CLI      │
│  (Express proxy) │ ──► │  with real tools │
└──────────────────┘     └──────────────────┘
```

Each proxy:
1. Receives HTTP request with prompt
2. Spawns Gemini CLI or Claude CLI
3. Returns CLI output as response

---

## Proxy Reference

| Proxy | Port | Backend | Purpose |
|-------|------|---------|---------|
| **HC-Opus** | 2410 | Claude CLI | Heavy reasoning, complex analysis |
| **HC-Pro** | 2411 | Gemini Pro CLI | QA, challenger reasoning |
| **HC-Flash** | 2412 | Gemini Flash CLI | Workers, scouts, code writing |
| **HC-Flash-light** | 2413 | Gemini Flash Lite CLI | Lightweight tasks |
| **HC-Open** | 2414 | OpenRouter + Local Tools | Coding with tool access |
| **HC-Image** | 2407 | Google Imagen | Image generation |

---

## Using the `hc` CLI

The `hc` command is the recommended way to spawn agents:

```bash
# Basic usage
hc <model> "prompt" [workdir]

# Examples
hc flash "Write tests for auth.py"
hc pro "Review this implementation"
hc opus "Design the architecture"
hc flash-light "Format this JSON"
hc open "Refactor with tools"
hc image "A sunset over mountains"
```

Model aliases:
- `flash` → HC-Flash (2412)
- `pro` → HC-Pro (2411)
- `opus` → HC-Opus (2410)
- `flash-light` → HC-Flash-light (2413)
- `open` → HC-Open (2414)
- `image` → HC-Image (2407)

---

## Agent-to-Proxy Mapping

| Agent Role | Proxy | Port | Why |
|------------|-------|------|-----|
| Workers/Scouts | HC-Flash | 2412 | Fast execution |
| Lightweight Tasks | HC-Flash-light | 2413 | Quick simple tasks |
| QA/Commanders | HC-Pro | 2411 | Challenger reasoning |
| Coding with Tools | HC-Open | 2414 | OpenRouter + local tools |
| Complex Reasoning | HC-Opus | 2410 | Heavy analysis |
| Image Generation | HC-Image | 2407 | Image creation |

---

## Programmatic Usage (curl)

For orchestrators and scripts:

```bash
# HC-Flash
curl -s -X POST http://localhost:2412/prompt \
  -H "Content-Type: application/json" \
  -d '{"prompt": "task", "workdir": "/path/to/project"}'

# HC-Pro
curl -s -X POST http://localhost:2411/prompt \
  -H "Content-Type: application/json" \
  -d '{"prompt": "task", "workdir": "/path/to/project"}'

# HC-Opus (counts against Anthropic subscription)
ANTHROPIC_BASE_URL=http://localhost:2410 claude --dangerously-skip-permissions -p "task"
```

---

## Starting/Stopping Proxies

```bash
# Start all proxies
.claude/scripts/start-proxies.sh

# Stop all proxies
.claude/scripts/stop-proxies.sh
```

---

## Health Checks

```bash
curl http://localhost:2407/health  # HC-Image
curl http://localhost:2410/health  # HC-Opus
curl http://localhost:2411/health  # HC-Pro
curl http://localhost:2412/health  # HC-Flash
curl http://localhost:2413/health  # HC-Flash-light
curl http://localhost:2414/health  # HC-Open
```

Expected response: `{"status":"healthy",...}`

---

## Cost Optimization

**Typical savings: 60-80% vs using Claude for everything**

| Role | Proxy | Why |
|------|-------|-----|
| Scouts (research) | HC-Flash | High volume, simple tasks |
| Workers (code) | HC-Flash | Fast iteration |
| QA/Commanders | HC-Pro | Needs reasoning |
| Coding with tools | HC-Open | OpenRouter access |
| Complex reasoning | HC-Opus | Heavy analysis only |

---

## Proxy Types

| Type | Proxies | How It Works |
|------|---------|--------------|
| Gemini CLI spawn | HC-Flash, HC-Pro, HC-Flash-light | Spawns `gemini` CLI with real tools |
| Claude CLI spawn | HC-Opus | Spawns `claude` CLI, uses existing auth |
| OpenRouter + Tools | HC-Open | OpenRouter API + 7 local file tools |
| Imagen | HC-Image | HTTP to Google Imagen API |

---

## Troubleshooting

### Proxy Connection Refused

```bash
# Check if running
curl http://localhost:2412/health

# Start proxies
.claude/scripts/start-proxies.sh

# Check logs
cat /tmp/h-claude/hc-flash.log
```

### Port Already in Use

```bash
# Stop existing proxies
.claude/scripts/stop-proxies.sh

# Or kill by port
lsof -ti:2412 | xargs kill -9
```

---

## Security Notes

1. **Proxies bind to localhost** by default (not exposed to network)
2. **CLI auth** - proxies use existing gemini/claude CLI authentication
3. **`--dangerously-skip-permissions`** required for non-interactive agents

---

*See also: [GET_STARTED.md](GET_STARTED.md) for installation*

# Baseline CRM Purple Agent

A2A-compliant Purple Agent for CRM task execution with **real database access**. Designed to be evaluated by the **Entropic CRMArena** Green Agent benchmark.

## Overview

This agent receives CRM tasks via A2A protocol and uses **Nemotron Ultra 253B** (NVIDIA's best instruction-tuned model) with direct SQLite database access to answer CRM questions.

**Model**: `nvidia/Llama-3_1-Nemotron-Ultra-253B-v1` (via Nebius Token Factory)  
**Database**: CRMArenaPro SQLite (84,000+ records, 27 tables)

## Key Features

- **Nemotron Ultra 253B**: Superior reasoning and efficiency
- **Real Database Access**: Queries actual CRMArenaPro SQLite database
- **ReAct Pattern**: Multi-turn reasoning with tool calling
- **XML Actions**: `<execute>`, `<describe>`, `<respond>` for clear structure
- **Schema Discovery**: Can describe tables to handle drift
- **Metrics Tracking**: Tokens, turns, queries, tool calls

## Project Structure

```
src/
├── server.py      # A2A server with agent card
├── executor.py    # A2A request handling
└── agent.py       # Nemotron 253B + SQLite agent
data/
└── (databases downloaded separately - see below)
Dockerfile         # Docker configuration
pyproject.toml     # Python dependencies
```

## Database Setup

The CRM databases (~88MB total) are not included in git. Choose one option:

**Option 1: Use Docker (Recommended)**
```bash
docker pull ghcr.io/rkstu/baseline-crm-agent:latest
```

**Option 2: Extract from Docker**
```bash
# Extract databases from Docker image
docker create --name temp ghcr.io/rkstu/baseline-crm-agent:latest
docker cp temp:/home/agent/data/crmarenapro_b2b_data.db ./data/
docker cp temp:/home/agent/data/crmarenapro_b2c_data.db ./data/
docker rm temp
```

**Option 3: Download from HuggingFace**
```bash
# The databases are part of Salesforce/CRMArenaPro dataset
pip install datasets
python -c "from datasets import load_dataset; ds = load_dataset('Salesforce/CRMArenaPro', 'b2b_db'); ds.save_to_disk('data/')"
```

## Quick Start

### Running Locally

```bash
# Install dependencies
uv sync

# Set API key
export NEBIUS_API_KEY=your_key_here

# Run the server
uv run src/server.py --host 127.0.0.1 --port 9010
```

### Running with Docker

```bash
# Build the image
docker build -t ghcr.io/rkstu/baseline-crm-agent:latest .

# Run the container
docker run -p 9010:9010 -e NEBIUS_API_KEY=$NEBIUS_API_KEY \
  ghcr.io/rkstu/baseline-crm-agent:latest
```

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `NEBIUS_API_KEY` | - | Nebius API key (preferred) |
| `OPENAI_API_KEY` | - | OpenAI-compatible API key (fallback) |
| `LLM_MODEL` | `nvidia/Llama-3_1-Nemotron-Ultra-253B-v1` | LLM model |
| `LLM_BASE_URL` | `https://api.tokenfactory.nebius.com/v1/` | API endpoint |
| `MAX_TURNS` | `8` | Maximum reasoning turns |
| `TEMPERATURE` | `0.1` | LLM sampling temperature |

## Agent Behavior

### Response Format

The agent uses XML-style actions:

```xml
<thought> Reasoning about the task </thought>
<execute> SELECT * FROM Case WHERE Status = 'Open' </execute>
```

Or:

```xml
<thought> Found the answer from query results </thought>
<respond> September </respond>
```

### Available Actions

| Action | Description | Example |
|--------|-------------|---------|
| `<execute>` | Run SQL query | `<execute> SELECT COUNT(*) FROM Lead </execute>` |
| `<describe>` | Get table schema | `<describe> Case </describe>` |
| `<respond>` | Submit final answer | `<respond> Authority </respond>` |

### Database Tables

27 CRM tables available:

- **Core**: Account, Contact, Lead, Case, User
- **Sales**: Opportunity, Quote, Order, Product2
- **Support**: Task, Event, VoiceCallTranscript__c, Knowledge__kav
- **Territory**: Territory2, UserTerritory2Association

## Task Format

The Green Agent sends tasks in this format:

```json
{
  "type": "crm_task",
  "task_id": "123",
  "task_category": "monthly_trend_analysis",
  "prompt": "Which month has the highest number of cases for OptiPower Max?",
  "required_context": "Product and case information...",
  "config": {"org_type": "b2b"},
  "entropy": {"drift_level": "low", "rot_level": "low"}
}
```

The Purple Agent responds with:

```json
{
  "task_id": "123",
  "answer": "September",
  "category": "monthly_trend_analysis",
  "metrics": {
    "tokens": 1157,
    "tool_calls": 2,
    "queries": 2,
    "turns": 3
  }
}
```

## Performance Comparison

| Model | Turns | Tokens | Correct |
|-------|-------|--------|---------|
| Llama 3.3 70B | 5 | 7,585 | ✅ |
| **Nemotron Ultra 253B** | **1** | **1,157** | ✅ |

Nemotron Ultra 253B is **5x faster** and **6.5x more token efficient**.

## Testing with Green Agent

```bash
# Terminal 1: Green Agent (port 9009)
cd ../entropic-crmarena
source ../../.env
uv run src/server.py --host 127.0.0.1 --port 9009

# Terminal 2: Purple Agent (port 9010)
cd ../baseline-crm-agent
source ../../.env
uv run src/server.py --host 127.0.0.1 --port 9010

# Terminal 3: Run comprehensive test
cd ../entropic-crmarena
uv run python ../../scripts/test_comprehensive_local.py
```

## Publishing

```bash
# Build 
docker build -t ghcr.io/rkstu/baseline-crm-agent:latest .

# Push to GHCR
echo $GITHUB_TOKEN | docker login ghcr.io -u USERNAME --password-stdin
docker push ghcr.io/rkstu/baseline-crm-agent:latest
```

## A2A Protocol

The agent exposes:
- `/.well-known/agent.json` - Agent card with skills
- `/` (POST) - A2A message endpoint

## Skills

| Skill | Description |
|-------|-------------|
| CRM Database Query | Execute SQL on CRM database |
| Schema Discovery | Describe table structures |
| Multi-hop Reasoning | Chain queries for complex tasks |

## License

MIT

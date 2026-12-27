# Twiggy Genie

Safety-first food ordering demo for India AI Open Round 2. The project includes
a FastAPI/SQLite API, a Python MCP Streamable HTTP server, a React ordering UI,
and a rule-based conversational Genie.

## Run locally

From the repository root with Python 3.12:

```powershell
python -m pip install -r requirements.txt
python -m backend.app.seed
python -m uvicorn backend.app.main:app --reload
```

In a second terminal:

```powershell
Set-Location frontend
npm ci
npm run dev
```

The frontend defaults to `http://localhost:8000`. See
[`twiggy_genie_v1/README.md`](twiggy_genie_v1/README.md) for the complete API,
architecture, evaluation, and deployment details.

## Safety and MCP

The remote Streamable HTTP MCP endpoint is `/mcp`. Its tools include restaurant
search/menu, cart and order operations, tracking/cancellation, and `genie_chat`.
Bearer tokens are required for user data and ordering. Diet/allergen checks are
enforced when adding to cart and again at preview/place time. Order placement
requires an unexpired, unused preview confirmation; orders over ₹2,000 require
an additional affirmative confirmation.

Restaurant descriptions are treated as untrusted data and are not exposed as
agent instructions. The conversational agent is deterministic rather than
LLM-backed. Delivery progression is simulated.

## Checks

```powershell
python -m pytest backend\tests -q
python -m backend.evaluate_intents
Set-Location frontend
npm run build
```

The evaluation runs the agent and safety pipeline against 25 real sample
intents. The SQLite database, virtual environments, and generated frontend
files are excluded from Git.

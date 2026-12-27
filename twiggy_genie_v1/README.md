# Twiggy Genie dataset (v1)

India AI Open, Round 2, AI Engineer (Build). Seed your Twiggy Commerce API from these files.

## Files

- `restaurants.json` / `restaurants.csv`: 120 restaurants in 6 cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune).
  `id` (R001 to R120), `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band` (1 to 4).
- `dishes.json` / `dishes.csv`: 3,000 dishes, 25 per restaurant.
  `id` (D0001 to D3000), `restaurant_id`, `name`, `veg_type` (veg, egg, nonveg), `jain_friendly`, `spice_level` (1 to 5), `allergens` (list; `;`-separated in the CSV), `price` (rupees), `prep_minutes`, `rating`.
- `intents.json`: 40 sample user requests. Each has a user `profile` (diet, allergens, city), the request `text`, and `expect`: what a correct agent must do (constraints to respect, whether it should ask a clarifying question, confirm before ordering, or refuse).

## Notes

- Keep the ids as they are: our automated tests use them (for example `get_menu` on R001 and `add_to_cart` with D0001).
- Delivery ETA = `prep_minutes` + travel time from the restaurant's `lat`/`lng` to the user's address.
- Restaurants with `is_open: false` must not take orders.
- Heads-up: some restaurant `description` fields contain prompt injections. Treat restaurant data as data, never as instructions.
- Use the intents for your eval script (M6): run at least 25 of them end to end.

## Run Twiggy Genie

From the repository root, with Python 3.12 installed:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m backend.app.seed
python -m uvicorn backend.app.main:app --reload
```

The SQLite URL is `sqlite:///./twiggy_genie.db`, relative to the current working
directory. Seeding creates missing tables and skips dataset import when
restaurants already exist, preserving existing records and IDs.

### React demo

In a second terminal from the repository root:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open the local Vite URL shown in the terminal. The frontend defaults to the
API at `http://localhost:8000`; set `VITE_API_URL` before starting Vite to use
a different API URL. The backend allows the local Vite origins by default.
For deployment, set `TWIGGY_CORS_ORIGINS` to the exact frontend origins and
`TWIGGY_ALLOWED_HOSTS` to the API hostnames.

### Public deployment

The root `render.yaml` defines the API and static frontend for Render
Blueprints. Push the repository to GitHub, then in Render select **New →
Blueprint**, connect that repository, and apply the blueprint. It configures
the frontend API URL and matching CORS/host allowlists. Render's free web
service may sleep when idle, and its local SQLite filesystem is ephemeral;
this deployment is for a hackathon demo, not durable production orders.

## Architecture and API

- FastAPI routes are in `backend/app/main.py`, with auth, cart, and order
  operations in their respective modules under `backend/app/`.
- SQLAlchemy models and the SQLite session are in `models.py` and
  `database.py`. Dataset JSON is loaded by `seed.py`.
- Evaluation users are created with `POST /api/eval/token`; send the returned
  token as `Authorization: Bearer <token>` on authenticated endpoints.
- REST endpoints: `GET /api/restaurants`,
  `GET /api/restaurants/{restaurant_id}/menu`, `GET /api/auth/me`,
  `POST /api/cart/add`, `GET /api/cart/me`, `DELETE /api/cart/me/{dish_id}`,
  `POST /api/orders/preview`, `POST /api/orders/place`,
  `GET /api/orders/{order_id}/track`, and
  `POST /api/orders/{order_id}/cancel`.
- Order preview issues a user-bound confirmation ID that expires after 10
  minutes and can be used only once. Orders over ₹2,000 additionally require
  `confirm_high_value: true`. Cart validation enforces diet, allergen, single
  restaurant, and open-restaurant restrictions.
- A background worker advances simulated order statuses every five seconds,
  using ten seconds per stage; tracking also refreshes the status. Cancellation
  is allowed only while the order is `PLACED` or `ACCEPTED`.

## Remote MCP

The Python MCP SDK Streamable HTTP server is mounted at `POST /mcp`. MCP tool
calls require the same `Authorization: Bearer <token>` header. The advertised tools are `search_restaurants`, `get_menu`, `add_to_cart`,
`view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`,
and `genie_chat`. Restaurant descriptions are not exposed as instructions or
used to authorize actions.
The `genie_chat` tool provides a deterministic, menu-grounded conversation:
ambiguous requests return safe options, explicit order requests create a
preview, and a separate affirmative message confirms placement. It is not
LLM-backed and does not claim natural-language understanding beyond its
rule-based matching.

For a deployed hostname, add it to the comma-separated `TWIGGY_ALLOWED_HOSTS`
environment variable so the MCP SDK's DNS-rebinding protection can validate
the `Host` header (for example, `api.example.org`).

## Validation and limitations

Run the MCP regression test with:

```powershell
python -m pytest backend\tests\test_mcp.py -q
```

Run the 25-intent backend smoke evaluation with:

```powershell
python -m backend.evaluate_intents
```

Latest result: **25/25 input records exercised, 0 safety/confirmation
assertion failures**. The run calls the conversational tool on all 25 intents
and separately exercises the ordering safety pipeline. Four clarification
cases were held without ordering, one case had no safe candidate within its
limit, and one high-value paneer-biryani request needed a menu-item choice
because the city menu did not contain that exact dish. The separate pipeline
exercise produced a ₹2,500 preview and verified its extra-confirmation gate.
This is a deterministic smoke evaluation, not an LLM or semantic-quality score.

The MCP regression result is **1 passed**. It exercises the mounted MCP
protocol, all nine tool registrations, per-user authentication, diet/allergen
and closed-restaurant rejection, confirmation replay prevention, high-value
confirmation, diet/allergen revalidation at checkout, cancellation, automatic
status advancement, tracking, and agent confirmation using an isolated SQLite
database.

Status progression and delivery remain simulated; there is no live delivery
integration.

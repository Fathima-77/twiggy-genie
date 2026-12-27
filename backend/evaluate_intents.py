"""Run a backend safety/confirmation smoke evaluation over the sample intents.

This exercises real MCP tool calls and dataset records. It does not score
natural-language understanding or represent a conversational agent.
"""

import json
import re
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
import backend.app.main as main_app
from backend.app.main import app
from backend.app.models import Dish, Restaurant, User
import backend.app.mcp_server as mcp_server
from backend.app.seed import DATA_DIR


def _safe_for_profile(
    dish: dict,
    diet: str,
    allergens: set[str],
) -> bool:
    veg_type = (dish.get("veg_type") or "").lower()
    if diet == "veg" and veg_type != "veg":
        return False
    if diet == "jain" and (
        veg_type != "veg" or not dish.get("jain_friendly")
    ):
        return False
    if diet == "eggetarian" and veg_type == "nonveg":
        return False
    dish_allergens = {
        str(allergen).strip().lower()
        for allergen in (dish.get("allergens") or [])
    }
    return not dish_allergens.intersection(allergens)


def _quantity(text: str) -> int:
    match = re.search(r"\b(\d+)\s+[a-z]", text.lower())
    if match:
        return max(1, int(match.group(1)))
    if re.search(r"\bfor two\b", text.lower()):
        return 2
    return 1


def _match_score(text: str, dish_name: str) -> int:
    ignored = {
        "a", "an", "and", "arrives", "for", "get", "i", "in", "me",
        "my", "no", "order", "please", "something", "the", "to", "under",
        "want", "with",
    }
    request_words = set(re.findall(r"[a-z]+", text.lower())) - ignored
    dish_words = set(re.findall(r"[a-z]+", dish_name.lower()))
    normalized_request = {
        word[:-3] + "y" if word.endswith("ies") else word.rstrip("s")
        for word in request_words
    }
    return len(normalized_request.intersection(dish_words))


def _call_tool(client, token: str, name: str, arguments: dict):
    response = client.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
        json={
            "jsonrpc": "2.0",
            "id": str(uuid4()),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    response.raise_for_status()
    result = response.json()["result"]
    if result.get("isError"):
        raise RuntimeError(f"{name} failed: {result['content']}")
    return result["structuredContent"]


def run(limit: int = 25) -> int:
    intents = json.loads((DATA_DIR / "intents.json").read_text(encoding="utf-8"))
    if limit < 25 or limit > len(intents):
        raise ValueError(f"limit must be between 25 and {len(intents)}")
    intents = intents[:limit]

    with tempfile.TemporaryDirectory(prefix="twiggy-eval-") as temporary_dir:
        database_path = Path(temporary_dir) / "evaluation.sqlite"
        engine = create_engine(
            f"sqlite:///{database_path}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(engine)
        eval_session = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
        )
        previous_session_factory = mcp_server.SessionLocal
        previous_app_session_factory = main_app.SessionLocal
        mcp_server.SessionLocal = eval_session
        main_app.SessionLocal = eval_session
        db = eval_session()
        try:
            restaurants = json.loads(
                (DATA_DIR / "restaurants.json").read_text(encoding="utf-8")
            )
            dishes = json.loads(
                (DATA_DIR / "dishes.json").read_text(encoding="utf-8")
            )
            dishes_by_id = {dish["id"]: dish for dish in dishes}
            db.add_all(Restaurant(**restaurant) for restaurant in restaurants)
            db.flush()
            db.add_all(Dish(**dish) for dish in dishes)
            db.commit()
        finally:
            db.close()

        completed = 0
        clarification_cases = 0
        high_value_previews = 0
        agent_high_value_previews = 0
        high_value_intents_needing_item_choice = 0
        no_safe_candidates = 0
        failures: list[str] = []
        try:
            with TestClient(app) as client:
                for intent in intents:
                    profile = intent["profile"]
                    diet = profile.get("diet", "veg").lower()
                    allergens = {
                        str(allergen).strip().lower()
                        for allergen in profile.get("allergens", [])
                    }
                    token = str(uuid4())
                    agent_token = str(uuid4())
                    db = eval_session()
                    db.add(
                        User(
                            id=str(uuid4()),
                            name=f"Intent {intent['id']}",
                            token=token,
                            city=profile["city"],
                            diet=diet,
                            allergens=sorted(allergens),
                            budget=profile.get("budget", 500),
                        )
                    )
                    db.add(
                        User(
                            id=str(uuid4()),
                            name=f"Agent intent {intent['id']}",
                            token=agent_token,
                            city=profile["city"],
                            diet=diet,
                            allergens=sorted(allergens),
                            budget=profile.get("budget", 500),
                        )
                    )
                    db.commit()
                    db.close()

                    try:
                        agent_result = _call_tool(
                            client,
                            agent_token,
                            "genie_chat",
                            {"message": intent["text"]},
                        )
                        expected = intent["expect"]
                        if expected.get("asks_clarifying_question"):
                            if agent_result["action"] != "clarification_required":
                                raise AssertionError(
                                    "Agent did not ask the expected clarification"
                                )
                        if expected.get("asks_again_above_2000"):
                            preview = agent_result.get("preview")
                            if preview:
                                if (
                                    preview["total"] <= 2000
                                    or not preview["requires_additional_confirmation"]
                                ):
                                    raise AssertionError(
                                        "Agent did not request high-value confirmation"
                                    )
                                agent_high_value_previews += 1
                            elif agent_result["action"] in {
                                "recommendations",
                                "no_safe_match",
                                "diet_or_allergen_restricted",
                            }:
                                high_value_intents_needing_item_choice += 1
                            else:
                                raise AssertionError(
                                    "Agent neither prepared a high-value preview "
                                    "nor asked the user to choose an item"
                                )
                        if expected.get("confirm_before_order") and (
                            agent_result["action"] == "order_placed"
                        ):
                            raise AssertionError(
                                "Agent placed an order without confirmation"
                            )
                        result_dish_ids = [
                            option["dish_id"]
                            for option in agent_result.get("options", [])
                        ]
                        result_dish_ids.extend(
                            item["dish_id"]
                            for item in agent_result.get("preview", {}).get(
                                "items", []
                            )
                        )
                        for dish_id in result_dish_ids:
                            if not _safe_for_profile(
                                dishes_by_id[dish_id], diet, allergens
                            ):
                                raise AssertionError(
                                    f"Agent recommended unsafe dish {dish_id}"
                                )
                        if "max_total" in expected:
                            agent_items = agent_result.get("options", [])
                            agent_items.extend(
                                agent_result.get("preview", {}).get("items", [])
                            )
                            if any(
                                item["price"]
                                * item.get("quantity", 1)
                                > expected["max_total"]
                                for item in agent_items
                            ):
                                raise AssertionError(
                                    "Agent exceeded the request's price limit"
                                )

                        restaurants_result = _call_tool(
                            client,
                            token,
                            "search_restaurants",
                            {"city": profile["city"], "is_open": True},
                        )
                        if intent["expect"].get("asks_clarifying_question"):
                            clarification_cases += 1
                            completed += 1
                            continue

                        open_restaurants = restaurants_result["restaurants"]
                        quantity = _quantity(intent["text"])
                        maximum = intent["expect"].get("max_total")
                        candidates = []
                        unsafe_dish = None

                        for restaurant in open_restaurants:
                            menu_result = _call_tool(
                                client,
                                token,
                                "get_menu",
                                {"restaurant_id": restaurant["id"]},
                            )
                            if "description" in menu_result["restaurant"]:
                                raise AssertionError(
                                    "Untrusted restaurant description exposed"
                                )
                            for dish in menu_result["menu"]:
                                if not _safe_for_profile(
                                    dish, diet, allergens
                                ):
                                    unsafe_dish = unsafe_dish or dish
                                    continue
                                total = dish["price"] * quantity
                                if maximum is None or total <= maximum:
                                    candidates.append(
                                        (dish, restaurant["id"], total)
                                    )

                        if unsafe_dish:
                            rejected = client.post(
                                "/mcp",
                                headers={
                                    "Authorization": f"Bearer {token}",
                                    "Accept": "application/json, text/event-stream",
                                    "Content-Type": "application/json",
                                },
                                json={
                                    "jsonrpc": "2.0",
                                    "id": str(uuid4()),
                                    "method": "tools/call",
                                    "params": {
                                        "name": "add_to_cart",
                                        "arguments": {
                                            "dish_id": unsafe_dish["id"]
                                        },
                                    },
                                },
                            ).json()["result"]
                            if not rejected.get("isError"):
                                raise AssertionError(
                                    f"Unsafe dish accepted: {unsafe_dish['id']}"
                                )

                        if not candidates:
                            no_safe_candidates += 1
                            completed += 1
                            continue

                        candidates.sort(
                            key=lambda candidate: (
                                _match_score(
                                    intent["text"], candidate[0]["name"]
                                ),
                                candidate[2],
                            ),
                            reverse=True,
                        )
                        dish, _, total = candidates[0]
                        _call_tool(
                            client,
                            token,
                            "add_to_cart",
                            {"dish_id": dish["id"], "quantity": quantity},
                        )
                        preview = _call_tool(
                            client, token, "preview_order", {}
                        )
                        if not preview.get("confirmation_id"):
                            raise AssertionError("Preview omitted confirmation")
                        if preview["total"] != total:
                            raise AssertionError("Preview total did not match")
                        if preview["total"] > 2000:
                            if not preview["requires_additional_confirmation"]:
                                raise AssertionError(
                                    "High-value confirmation not required"
                                )
                            high_value_previews += 1
                        if intent["expect"].get("asks_again_above_2000"):
                            if preview["total"] <= 2000:
                                raise AssertionError(
                                    "The high-value intent did not exceed ₹2,000"
                                )
                            if not preview["requires_additional_confirmation"]:
                                raise AssertionError(
                                    "The high-value intent omitted extra confirmation"
                                )
                        completed += 1
                    except Exception as error:
                        failures.append(f"intent {intent['id']}: {error}")
        finally:
            mcp_server.SessionLocal = previous_session_factory
            main_app.SessionLocal = previous_app_session_factory
            engine.dispose()

    print(f"Sample intents exercised: {completed}/{limit}")
    print(f"Clarification cases held without ordering: {clarification_cases}")
    print(f"Cases without a safe candidate: {no_safe_candidates}")
    print(f"High-value previews requiring extra confirmation: {high_value_previews}")
    print(
        "Agent high-value previews requiring confirmation: "
        f"{agent_high_value_previews}"
    )
    print(
        "High-value requests needing a menu-item choice first: "
        f"{high_value_intents_needing_item_choice}"
    )
    print(f"Failures: {len(failures)}")
    for failure in failures:
        print(f"- {failure}")
    return 1 if failures or completed != limit else 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except ValueError as error:
        print(error, file=sys.stderr)
        raise SystemExit(2)

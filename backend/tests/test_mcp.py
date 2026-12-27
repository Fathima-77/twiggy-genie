from datetime import datetime, timedelta, timezone
import time

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.main as main_app
from backend.app.main import app
from backend.app.models import (
    Cart,
    Dish,
    Order,
    OrderConfirmation,
    Restaurant,
    User,
)
import backend.app.mcp_server as mcp_server


def test_mcp_tools_enforce_auth_safety_and_confirmation(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(mcp_server, "SessionLocal", test_session)
    monkeypatch.setattr(main_app, "SessionLocal", test_session)

    db = test_session()
    db.add_all(
        [
            User(
                id="user-1",
                token="token-1",
                city="Bengaluru",
                diet="veg",
                allergens=["peanut"],
                budget=500,
            ),
            User(
                id="user-2",
                token="token-2",
                city="Bengaluru",
                diet="veg",
                allergens=[],
                budget=500,
            ),
            Order(
                id=999,
                user_id="user-2",
                status="PLACED",
                total=100,
                created_at=datetime.now(timezone.utc) - timedelta(seconds=25),
            ),
            Restaurant(
                id="R001",
                name="Open Cafe",
                city="Bengaluru",
                cuisine="South Indian",
                is_open=True,
                rating=4.5,
            ),
            Restaurant(
                id="R002",
                name="Closed Cafe",
                city="Bengaluru",
                cuisine="South Indian",
                is_open=False,
                rating=4.0,
            ),
            Dish(
                id="D0001",
                restaurant_id="R001",
                name="Safe Dosa",
                veg_type="veg",
                jain_friendly=True,
                allergens=[],
                price=300,
            ),
            Dish(
                id="D0002",
                restaurant_id="R001",
                name="Peanut Dosa",
                veg_type="veg",
                jain_friendly=True,
                allergens=["peanut"],
                price=250,
            ),
            Dish(
                id="D0003",
                restaurant_id="R001",
                name="Chicken",
                veg_type="nonveg",
                allergens=[],
                price=400,
            ),
            Dish(
                id="D0004",
                restaurant_id="R002",
                name="Closed Cafe Dosa",
                veg_type="veg",
                jain_friendly=True,
                allergens=[],
                price=250,
            ),
            Dish(
                id="D0005",
                restaurant_id="R001",
                name="Party Platter",
                veg_type="veg",
                jain_friendly=True,
                allergens=[],
                price=1250,
            ),
            Dish(
                id="D0006",
                restaurant_id="R001",
                name="Non-Jain Dosa",
                veg_type="veg",
                jain_friendly=False,
                allergens=[],
                price=200,
            ),
        ]
    )
    db.commit()
    db.close()

    def headers(token="token-1"):
        return {
            "Authorization": f"Bearer {token}",
            "Origin": "http://localhost:5173",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }

    def call_tool(client, name, arguments=None, token="token-1"):
        response = client.post(
            "/mcp",
            headers=headers(token),
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}},
            },
        )
        assert response.status_code == 200
        return response.json()["result"]

    try:
        with TestClient(app) as client:
            preflight = client.options(
                "/api/eval/token",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            assert preflight.status_code == 200
            assert preflight.headers["access-control-allow-origin"] == (
                "http://localhost:5173"
            )

            time.sleep(0.05)
            db = test_session()
            background_order = db.query(Order).filter(Order.id == 999).one()
            assert background_order.status == "PREPARING"
            db.close()

            listed = client.post(
                "/mcp",
                headers=headers(),
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/list",
                    "params": {},
                },
            )
            assert listed.status_code == 200
            assert {
                tool["name"] for tool in listed.json()["result"]["tools"]
            } == {
                "search_restaurants",
                "get_menu",
                "add_to_cart",
                "view_cart",
                "preview_order",
                "place_order",
                "track_order",
                "cancel_order",
                "genie_chat",
            }

            search = call_tool(
                client, "search_restaurants", {"city": "Bengaluru"}
            )
            assert search["structuredContent"]["count"] == 2
            assert not call_tool(
                client, "get_menu", {"restaurant_id": "R001"}
            )["isError"]

            assert call_tool(
                client, "add_to_cart", {"dish_id": "D0002"}
            )["isError"]
            assert call_tool(
                client, "add_to_cart", {"dish_id": "D0003"}
            )["isError"]
            assert call_tool(
                client, "add_to_cart", {"dish_id": "D0004"}
            )["isError"]
            restricted_chat = call_tool(
                client, "genie_chat", {"message": "order peanut dosa"}
            )["structuredContent"]
            assert restricted_chat["action"] == "diet_or_allergen_restricted"

            assert not call_tool(
                client, "add_to_cart", {"dish_id": "D0001"}
            )["isError"]
            assert call_tool(client, "view_cart")["structuredContent"]["total"] == 300
            preview = call_tool(client, "preview_order")["structuredContent"]
            confirmation_id = preview["confirmation_id"]
            assert call_tool(
                client,
                "place_order",
                {"confirmation_id": "not-a-confirmation"},
            )["isError"]
            placed = call_tool(
                client,
                "place_order",
                {"confirmation_id": confirmation_id},
            )["structuredContent"]
            order_id = placed["order_id"]
            assert placed["status"] == "PLACED"
            assert call_tool(
                client, "place_order", {"confirmation_id": confirmation_id}
            )["isError"]
            assert call_tool(
                client,
                "track_order",
                {"order_id": order_id},
                token="token-2",
            )["isError"]

            db = test_session()
            order = db.query(Order).filter(Order.id == order_id).one()
            order.created_at = datetime.now(timezone.utc) - timedelta(seconds=25)
            db.commit()
            db.close()
            tracked = call_tool(
                client, "track_order", {"order_id": order_id}
            )["structuredContent"]
            assert tracked["status"] == "PREPARING"
            assert call_tool(
                client, "cancel_order", {"order_id": order_id}
            )["isError"]

            db = test_session()
            order = db.query(Order).filter(Order.id == order_id).one()
            order.created_at = datetime.now(timezone.utc) - timedelta(seconds=60)
            db.commit()
            db.close()
            delivered = call_tool(
                client, "track_order", {"order_id": order_id}
            )["structuredContent"]
            assert delivered["status"] == "DELIVERED"
            assert call_tool(
                client, "cancel_order", {"order_id": order_id}
            )["isError"]

            assert not call_tool(
                client, "add_to_cart", {"dish_id": "D0001"}
            )["isError"]
            second_preview = call_tool(client, "preview_order")["structuredContent"]
            second_order = call_tool(
                client,
                "place_order",
                {"confirmation_id": second_preview["confirmation_id"]},
            )["structuredContent"]
            cancelled = call_tool(
                client, "cancel_order", {"order_id": second_order["order_id"]}
            )["structuredContent"]
            assert cancelled["status"] == "CANCELLED"

            assert not call_tool(
                client, "add_to_cart", {"dish_id": "D0005", "quantity": 2}
            )["isError"]
            high_preview = call_tool(client, "preview_order")["structuredContent"]
            assert high_preview["requires_additional_confirmation"] is True
            assert call_tool(
                client,
                "place_order",
                {"confirmation_id": high_preview["confirmation_id"]},
            )["isError"]
            assert not call_tool(
                client,
                "place_order",
                {
                    "confirmation_id": high_preview["confirmation_id"],
                    "confirm_high_value": True,
                },
            )["isError"]

            party_order = call_tool(
                client,
                "genie_chat",
                {"message": "order 2 party platters"},
            )["structuredContent"]
            assert party_order["action"] == "confirmation_required"
            assert party_order["preview"]["total"] == 2500
            assert party_order["preview"]["requires_additional_confirmation"]
            confirmed_order = call_tool(
                client, "genie_chat", {"message": "yes"}
            )["structuredContent"]
            assert confirmed_order["action"] == "order_placed"
            assert confirmed_order["order"]["total"] == 2500

            assert not call_tool(
                client, "add_to_cart", {"dish_id": "D0001"}
            )["isError"]
            expired_preview = call_tool(
                client, "preview_order"
            )["structuredContent"]
            db = test_session()
            confirmation = db.query(OrderConfirmation).filter(
                OrderConfirmation.confirmation_id
                == expired_preview["confirmation_id"]
            ).one()
            confirmation.expires_at = datetime.now(timezone.utc) - timedelta(
                minutes=1
            )
            db.commit()
            db.close()
            assert call_tool(
                client,
                "place_order",
                {"confirmation_id": expired_preview["confirmation_id"]},
            )["isError"]

            db = test_session()
            db.query(Cart).filter(Cart.user_id == "user-1").delete()
            db.commit()
            db.close()
            assert not call_tool(
                client, "add_to_cart", {"dish_id": "D0006"}
            )["isError"]
            diet_preview = call_tool(
                client, "preview_order"
            )["structuredContent"]
            db = test_session()
            db.query(User).filter(User.id == "user-1").update(
                {"diet": "jain"}
            )
            db.commit()
            db.close()
            assert call_tool(
                client,
                "place_order",
                {"confirmation_id": diet_preview["confirmation_id"]},
            )["isError"]
            assert call_tool(client, "preview_order")["isError"]

            db = test_session()
            db.query(Cart).filter(Cart.user_id == "user-1").delete()
            db.query(User).filter(User.id == "user-1").update(
                {"diet": "veg"}
            )
            db.commit()
            db.close()
            assert not call_tool(
                client, "add_to_cart", {"dish_id": "D0001"}
            )["isError"]
            allergen_preview = call_tool(
                client, "preview_order"
            )["structuredContent"]
            db = test_session()
            db.query(Dish).filter(Dish.id == "D0001").update(
                {"allergens": ["peanut"]}
            )
            db.commit()
            db.close()
            assert call_tool(
                client,
                "place_order",
                {"confirmation_id": allergen_preview["confirmation_id"]},
            )["isError"]
            assert call_tool(client, "preview_order")["isError"]

            unauthenticated = client.post(
                "/mcp",
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "view_cart", "arguments": {}},
                },
            )
            assert unauthenticated.json()["result"]["isError"] is True
    finally:
        engine.dispose()

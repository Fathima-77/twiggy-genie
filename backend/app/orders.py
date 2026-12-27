
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from .database import get_db
from .models import (
    Cart,
    Dish,
    Restaurant,
    User,
    Order,
    OrderItem,
    OrderConfirmation
)
from .auth import get_current_user
from .cart import check_diet_and_allergens

router = APIRouter(prefix="/api/orders", tags=["Orders"])
ORDER_STATUSES = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
)
ORDER_STATUS_INTERVAL_SECONDS = 10


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


def get_cart_snapshot(db: Session, user: User):
    cart_items = db.query(Cart).filter(
        Cart.user_id == user.id
    ).all()

    if not cart_items:
        raise HTTPException(400, "Your cart is empty")

    snapshot = []
    total = 0
    restaurant_id = None

    for item in cart_items:
        dish = db.query(Dish).filter(
            Dish.id == item.dish_id
        ).first()

        if not dish:
            raise HTTPException(404, f"Dish {item.dish_id} not found")

        check_diet_and_allergens(user, dish)

        restaurant = db.query(Restaurant).filter(
            Restaurant.id == dish.restaurant_id
        ).first()

        if not restaurant or not restaurant.is_open:
            raise HTTPException(400, "Restaurant is closed")

        if restaurant_id is None:
            restaurant_id = restaurant.id
        elif restaurant_id != restaurant.id:
            raise HTTPException(
                400,
                "Your cart contains dishes from multiple restaurants"
            )

        subtotal = dish.price * item.quantity
        total += subtotal

        snapshot.append({
            "dish_id": dish.id,
            "name": dish.name,
            "price": dish.price,
            "quantity": item.quantity,
            "subtotal": subtotal
        })

    return snapshot, total


def advance_order_status(order: Order) -> bool:
    if order.status not in ORDER_STATUSES:
        return False

    created_at = order.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    elapsed = (datetime.now(timezone.utc) - created_at).total_seconds()
    next_index = min(
        int(elapsed // ORDER_STATUS_INTERVAL_SECONDS),
        len(ORDER_STATUSES) - 1,
    )
    current_index = ORDER_STATUSES.index(order.status)

    if next_index > current_index:
        order.status = ORDER_STATUSES[next_index]
        return True

    return False


def progress_pending_orders(db: Session) -> int:
    orders = db.query(Order).filter(
        Order.status.in_(ORDER_STATUSES)
    ).all()
    changed = sum(advance_order_status(order) for order in orders)
    if changed:
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise
    return changed


@router.post("/preview")
def preview_order(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    snapshot, total = get_cart_snapshot(db, user)

    confirmation_id = str(uuid4())

    confirmation = OrderConfirmation(
        confirmation_id=confirmation_id,
        user_id=user.id,
        total=total,
        cart_snapshot=snapshot,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        used=False
    )

    db.add(confirmation)
    db.commit()

    return {
        "message": "Order preview generated successfully",
        "confirmation_id": confirmation_id,
        "items": snapshot,
        "total": round(total, 2),
        "budget": user.budget,
        "requires_additional_confirmation": total > 2000,
        "budget_warning": (
            "Your order exceeds ₹2,000. Additional confirmation is required."
            if total > 2000 else None
        ),
        "expires_in_minutes": 10
    }


@router.post("/place")
def place_order(
    request: PlaceOrderRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    confirmation = db.query(OrderConfirmation).filter(
        OrderConfirmation.confirmation_id == request.confirmation_id,
        OrderConfirmation.user_id == user.id
    ).first()

    if not confirmation:
        raise HTTPException(
            400,
            "Invalid confirmation ID"
        )

    if confirmation.used:
        raise HTTPException(
            400,
            "This confirmation ID has already been used"
        )

    expiry = confirmation.expires_at

    # SQLite may return a timezone-naive datetime.
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)

    if datetime.now(timezone.utc) > expiry:
        raise HTTPException(
            400,
            "Confirmation ID has expired. Please preview your order again."
        )

    if confirmation.total > 2000 and not request.confirm_high_value:
        raise HTTPException(
            400,
            "Order exceeds ₹2,000. Explicit additional confirmation is required."
        )

    current_snapshot, current_total = get_cart_snapshot(db, user)

    if current_snapshot != confirmation.cart_snapshot:
        raise HTTPException(
            400,
            "Your cart has changed. Please preview your order again."
        )

    if round(current_total, 2) != round(confirmation.total, 2):
        raise HTTPException(
            400,
            "Order total has changed. Please preview your order again."
        )

    try:
        new_order = Order(
            user_id=user.id,
            status="PLACED",
            total=current_total,
            confirmation_id=confirmation.confirmation_id
        )

        db.add(new_order)
        db.flush()

        for item in current_snapshot:
            order_item = OrderItem(
                order_id=new_order.id,
                dish_id=item["dish_id"],
                quantity=item["quantity"]
            )
            db.add(order_item)

        confirmation.used = True

        db.query(Cart).filter(
            Cart.user_id == user.id
        ).delete()

        db.commit()
        db.refresh(new_order)

        return {
            "message": "Order placed successfully",
            "order_id": new_order.id,
            "confirmation_id": confirmation.confirmation_id,
            "status": new_order.status,
            "total": round(new_order.total, 2)
        }

    except Exception:
        db.rollback()
        raise HTTPException(
            500,
            "Unable to place order. Please try again."
        )

@router.get("/{order_id}/track")
def track_order(
    order_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    order = db.query(Order).filter(
        Order.id == order_id,
        Order.user_id == user.id
    ).first()

    if not order:
        raise HTTPException(404, "Order not found")

    if advance_order_status(order):
        db.commit()

    items = db.query(OrderItem).filter(
        OrderItem.order_id == order.id
    ).all()

    order_items = []

    for item in items:
        dish = db.query(Dish).filter(
            Dish.id == item.dish_id
        ).first()

        order_items.append({
            "dish_id": item.dish_id,
            "dish_name": dish.name if dish else "Unknown dish",
            "quantity": item.quantity
        })

    return {
        "order_id": order.id,
        "status": order.status,
        "total": order.total,
        "items": order_items,
        "created_at": order.created_at
    }


@router.post("/{order_id}/cancel")
def cancel_order(
    order_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    order = db.query(Order).filter(
        Order.id == order_id,
        Order.user_id == user.id
    ).first()

    if not order:
        raise HTTPException(404, "Order not found")

    advance_order_status(order)
    if order.status not in ("PLACED", "ACCEPTED"):
        raise HTTPException(
            400,
            f"Order cannot be cancelled while {order.status.lower().replace('_', ' ')}"
        )

    order.status = "CANCELLED"
    db.commit()
    return {"order_id": order.id, "status": order.status}

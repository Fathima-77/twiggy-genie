
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from .database import get_db
from .models import Cart, Dish, Restaurant, User
from .auth import get_current_user

router = APIRouter(prefix="/api/cart", tags=["Cart"])


class AddToCartRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1)


def check_diet_and_allergens(user: User, dish: Dish):
    diet = user.diet.lower()
    veg_type = (dish.veg_type or "").lower()

    if diet == "veg" and veg_type != "veg":
        raise HTTPException(
            400, "This dish does not match your vegetarian diet"
        )

    if diet == "jain":
        if veg_type != "veg" or not dish.jain_friendly:
            raise HTTPException(
                400, "This dish is not Jain-friendly"
            )

    if diet == "eggetarian" and veg_type == "nonveg":
        raise HTTPException(
            400, "Non-vegetarian dishes are not allowed"
        )

    dish_allergens = {
        str(a).strip().lower()
        for a in (dish.allergens or [])
    }

    user_allergens = {
        str(a).strip().lower()
        for a in (user.allergens or [])
    }

    conflicts = dish_allergens.intersection(user_allergens)

    if conflicts:
        raise HTTPException(
            400,
            detail={
                "message": "Dish contains your restricted allergens",
                "allergens": sorted(conflicts)
            }
        )


@router.post("/add")
def add_to_cart(
    request: AddToCartRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    dish = db.query(Dish).filter(
        Dish.id == request.dish_id
    ).first()

    if not dish:
        raise HTTPException(404, "Dish not found")

    restaurant = db.query(Restaurant).filter(
        Restaurant.id == dish.restaurant_id
    ).first()

    if not restaurant or not restaurant.is_open:
        raise HTTPException(400, "Restaurant is closed")

    check_diet_and_allergens(user, dish)

    existing_items = db.query(Cart).filter(
        Cart.user_id == user.id
    ).all()

    for existing in existing_items:
        existing_dish = db.query(Dish).filter(
            Dish.id == existing.dish_id
        ).first()

        if existing_dish and existing_dish.restaurant_id != dish.restaurant_id:
            raise HTTPException(
                400,
                "Please clear your cart before choosing another restaurant"
            )

    item = db.query(Cart).filter(
        Cart.user_id == user.id,
        Cart.dish_id == request.dish_id
    ).first()

    if item:
        item.quantity += request.quantity
    else:
        item = Cart(
            user_id=user.id,
            dish_id=request.dish_id,
            quantity=request.quantity
        )
        db.add(item)

    db.commit()

    return {
        "message": "Dish added to cart",
        "user_id": user.id,
        "dish_id": request.dish_id,
        "quantity": item.quantity
    }


@router.get("/me")
def view_cart(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    items = db.query(Cart).filter(
        Cart.user_id == user.id
    ).all()

    result = []
    total = 0

    for item in items:
        dish = db.query(Dish).filter(
            Dish.id == item.dish_id
        ).first()

        if dish:
            subtotal = dish.price * item.quantity
            total += subtotal

            result.append({
                "dish_id": dish.id,
                "name": dish.name,
                "price": dish.price,
                "quantity": item.quantity,
                "subtotal": subtotal
            })

    return {
        "user_id": user.id,
        "items": result,
        "total": total
    }


@router.delete("/me/{dish_id}")
def remove_from_cart(
    dish_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    item = db.query(Cart).filter(
        Cart.user_id == user.id,
        Cart.dish_id == dish_id
    ).first()

    if not item:
        raise HTTPException(404, "Cart item not found")

    db.delete(item)
    db.commit()

    return {"message": "Dish removed from cart"}

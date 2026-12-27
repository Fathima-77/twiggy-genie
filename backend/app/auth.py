
from fastapi import (
    APIRouter, Depends, HTTPException
)
from fastapi.security import (
    HTTPBearer, HTTPAuthorizationCredentials
)
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from typing import Literal
from uuid import uuid4
import secrets

from .database import get_db
from .models import User

router = APIRouter(tags=["Authentication"])

security = HTTPBearer()


class UserProfile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = Field(default_factory=list)
    city: str
    budget: float = Field(default=500, gt=0)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
):
    token = credentials.credentials

    user = db.query(User).filter(
        User.token == token
    ).first()

    if not user:
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication token"
        )

    return user


@router.post("/api/eval/token", status_code=201)
def create_eval_user(
    profile: UserProfile,
    db: Session = Depends(get_db)
):
    user = User(
        id=str(uuid4()),
        name="Evaluation User",
        token=secrets.token_urlsafe(32),
        city=profile.city,
        diet=profile.diet,
        allergens=profile.allergens,
        budget=profile.budget
    )

    try:
        db.add(user)
        db.commit()
        db.refresh(user)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Unable to create evaluation user"
        )

    return {
        "message": "User created successfully",
        "user_id": user.id,
        "token": user.token,
        "profile": {
            "diet": user.diet,
            "allergens": user.allergens,
            "city": user.city,
            "budget": user.budget
        }
    }


@router.get("/api/auth/me")
def get_my_profile(
    user: User = Depends(get_current_user)
):
    return {
        "user_id": user.id,
        "city": user.city,
        "diet": user.diet,
        "allergens": user.allergens,
        "budget": user.budget
    }

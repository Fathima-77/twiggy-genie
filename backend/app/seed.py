
import json
from pathlib import Path

from .database import Base, engine, SessionLocal
from .models import Restaurant, Dish

DATA_DIR = (
    Path(__file__).resolve().parents[2] / "twiggy_genie_v1"
)


def load_json(filename):
    file_path = DATA_DIR / filename

    if not file_path.exists():
        raise FileNotFoundError(
            f"Dataset file not found: {file_path}"
        )

    with open(file_path, "r", encoding="utf-8") as file:
        return json.load(file)


def seed_database():
    Base.metadata.create_all(bind=engine)

    restaurants_data = load_json("restaurants.json")
    dishes_data = load_json("dishes.json")

    db = SessionLocal()

    try:
        if db.query(Restaurant).count() > 0:
            print("Database already contains restaurant data.")
            print("Skipping import to avoid duplicate records.")
            return

        restaurants = [
            Restaurant(**restaurant)
            for restaurant in restaurants_data
        ]

        db.add_all(restaurants)
        db.flush()

        dishes = [
            Dish(**dish)
            for dish in dishes_data
        ]

        db.add_all(dishes)
        db.commit()

        print("Dataset imported successfully!")
        print("Restaurants:", db.query(Restaurant).count())
        print("Dishes:", db.query(Dish).count())

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


if __name__ == "__main__":
    seed_database()

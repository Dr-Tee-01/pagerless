"""Fill the database with fake products, so search and indexes have something to work on.

Usage (from services/catalog):  uv run python -m app.seed --count 5000
                                 uv run python -m app.seed --count 5000 --if-empty
Deterministic: the same --count always produces the same products (random seed 42).
--if-empty: do nothing if products already exist. Docker Compose runs the seed on EVERY
start (step 1.4), and without this flag each start would wipe and recreate the catalog.
"""

import argparse
import asyncio
import random

from app import db

CATALOG = {
    "books": (["Pocket", "Illustrated", "Complete", "Beginner's", "Advanced"], ["Guide to Python", "Cookbook", "Atlas", "Novel", "History of Space"]),
    "electronics": (["Wireless", "Compact", "Smart", "Noise-Cancelling", "Portable"], ["Headphones", "Speaker", "Charger", "Keyboard", "Webcam"]),
    "kitchen": (["Steel", "Non-stick", "Ceramic", "Electric", "Bamboo"], ["Pan", "Kettle", "Knife Set", "Blender", "Cutting Board"]),
    "sports": (["Pro", "Lightweight", "Training", "All-weather", "Kids'"], ["Football", "Yoga Mat", "Running Shoes", "Cricket Bat", "Water Bottle"]),
    "toys": (["Wooden", "Remote-control", "Glow-in-the-dark", "Magnetic", "Giant"], ["Car", "Puzzle", "Building Blocks", "Robot", "Train Set"]),
    "beauty": (["Herbal", "Organic", "Matte", "Hydrating", "Travel-size"], ["Face Wash", "Lipstick", "Shampoo", "Sunscreen", "Moisturiser"]),
    "garden": (["Hanging", "Self-watering", "Solar", "Folding", "Clay"], ["Planter", "Lamp", "Hose", "Chair", "Seed Kit"]),
    "office": (["Ergonomic", "Recycled", "Adjustable", "Magnetic", "Executive"], ["Chair", "Notebook", "Desk Lamp", "Whiteboard", "Pen Set"]),
}
PRICE_RANGE_CENTS = {
    "books": (19900, 149900), "electronics": (49900, 2499900), "kitchen": (29900, 899900),
    "sports": (19900, 999900), "toys": (14900, 499900), "beauty": (9900, 199900),
    "garden": (19900, 599900), "office": (4900, 1999900),
}


def fake_products(count: int) -> list[dict]:
    rng = random.Random(42)
    products = []
    for i in range(count):
        category = rng.choice(list(CATALOG))
        adjectives, nouns = CATALOG[category]
        adjective, noun = rng.choice(adjectives), rng.choice(nouns)
        low, high = PRICE_RANGE_CENTS[category]
        products.append({
            "name": f"{adjective} {noun} #{i + 1}",
            "description": f"A {adjective.lower()} {noun.lower()} from our {category} range.",
            "category": category,
            "price_cents": rng.randrange(low, high, 100),
            "stock": rng.randint(0, 500),
            "tags": [category, adjective.lower()],
        })
    return products


async def main(count: int, if_empty: bool = False) -> None:
    db.connect()
    try:
        collection = db.products()
        if if_empty:
            existing = await collection.count_documents({})
            if existing:
                await db.ensure_indexes()
                print(f"{collection.full_name} already has {existing} products: skipping seed (--if-empty)")
                return
        await collection.drop()  # start clean (also removes indexes)
        result = await collection.insert_many(fake_products(count))
        await db.ensure_indexes()
        names = [ix["name"] async for ix in await collection.list_indexes()]
        print(f"inserted {len(result.inserted_ids)} products into {collection.full_name}")
        print(f"indexes: {names}")
    finally:
        await db.disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=5000)
    parser.add_argument("--if-empty", action="store_true", help="only seed when there are no products yet")
    args = parser.parse_args()
    asyncio.run(main(args.count, args.if_empty))

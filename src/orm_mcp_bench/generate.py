import argparse
import base64
import hashlib
import hmac
import json
import os
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

SCHEMA = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    name VARCHAR NOT NULL,
    email VARCHAR NOT NULL,
    password VARCHAR NOT NULL,
    phone TEXT,
    country VARCHAR(2) NOT NULL,
    is_test TINYINT(1) NOT NULL DEFAULT 0,
    created_at DATETIME,
    updated_at DATETIME
);
CREATE TABLE products (
    id INTEGER PRIMARY KEY,
    sku VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    category VARCHAR NOT NULL,
    price NUMERIC(10, 3) NOT NULL,
    active TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME,
    updated_at DATETIME,
    deleted_at DATETIME
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    status VARCHAR NOT NULL,
    total NUMERIC(10, 3) NOT NULL,
    currency VARCHAR(3) NOT NULL DEFAULT 'KWD',
    delivery_address TEXT,
    card_token VARCHAR,
    refunded_at DATETIME,
    created_at DATETIME,
    updated_at DATETIME,
    deleted_at DATETIME
);
CREATE TABLE order_items (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL,
    price NUMERIC(10, 3) NOT NULL,
    created_at DATETIME,
    updated_at DATETIME
);
CREATE INDEX orders_user_id_index ON orders (user_id);
CREATE INDEX order_items_order_id_index ON order_items (order_id);
"""

FIRST = ["Amna", "Omar", "Sara", "Yousef", "Fatma", "Ali", "Noura", "Khalid", "Maryam", "Hamad", "Dana", "Bader", "Lulwa", "Faisal", "Hessa", "Nasser", "Reem", "Salem", "Shaikha", "Talal"]
LAST = ["Al-Sabah", "Al-Mutairi", "Al-Ajmi", "Al-Enezi", "Al-Rashidi", "Khan", "Haddad", "Al-Otaibi", "Al-Kandari", "Al-Shammari", "Dashti", "Behbehani"]
COUNTRIES = [("KW", 0.55), ("SA", 0.2), ("AE", 0.12), ("BH", 0.07), ("QA", 0.06)]
CATEGORIES = {
    "Chocolate": ["Dark Truffle Box", "Pistachio Bar", "Date Pralines", "Salted Caramel Bites", "Saffron Bonbons"],
    "Flowers": ["Rose Bouquet", "Tulip Bundle", "Orchid Pot", "Lily Arrangement", "Peony Box"],
    "Perfume": ["Oud Oil", "Rose Mist", "Amber Attar", "Musk Spray", "Bakhoor Set"],
    "Coffee": ["Arabic Coffee Blend", "Cardamom Roast", "Espresso Beans", "Dallah Gift Set", "Saffron Coffee"],
    "Gift Cards": ["Gift Card 10", "Gift Card 25", "Gift Card 50", "Gift Card 100", "Gift Card 200"],
}
STATUSES = [("paid", 0.74), ("pending", 0.09), ("cancelled", 0.08), ("failed", 0.09)]
START = datetime(2025, 1, 1)
END = datetime(2026, 11, 30, 23, 59, 59)
PASSWORD = "$2y$12$" + "Q" * 53
APP_KEY_ENV = "BENCH_APP_KEY"


def laravel_encrypt(value: str, key: bytes, rng: random.Random) -> str:
    iv = rng.randbytes(16)
    padder = padding.PKCS7(128).padder()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    ciphertext = encryptor.update(padder.update(value.encode()) + padder.finalize()) + encryptor.finalize()
    iv64 = base64.b64encode(iv).decode()
    value64 = base64.b64encode(ciphertext).decode()
    mac = hmac.new(key, (iv64 + value64).encode(), hashlib.sha256).hexdigest()
    payload = json.dumps({"iv": iv64, "value": value64, "mac": mac, "tag": ""}, separators=(",", ":"))

    return base64.b64encode(payload.encode()).decode()


def pick(rng: random.Random, weighted: list[tuple[str, float]]) -> str:
    return rng.choices([name for name, _ in weighted], [weight for _, weight in weighted])[0]


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def generate(path: Path, key: bytes, seed: int = 7, users: int = 2000) -> None:
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)

    span = (END - START).total_seconds()
    user_rows = []

    for user_id in range(1, users + 1):
        is_test = 1 if user_id % 40 == 0 else 0
        first, last = rng.choice(FIRST), rng.choice(LAST)
        name = f"Test Account {user_id}" if is_test else f"{first} {last}"
        email = f"qa+{user_id}@example.test" if is_test else f"{first.lower()}.{last.lower().replace('-', '')}{user_id}@example.com"
        joined = START + timedelta(seconds=rng.random() * span * 0.9)
        phone = laravel_encrypt(f"+965{rng.randint(50000000, 99999999)}", key, rng)
        user_rows.append((user_id, name, email, PASSWORD, phone, pick(rng, COUNTRIES), is_test, stamp(joined), stamp(joined)))

    db.executemany("INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", user_rows)

    product_rows = []
    product_id = 0

    for category, names in CATEGORIES.items():
        for name in names:
            for size in (["Digital", "Printed", "Boxed"] if category == "Gift Cards" else ["Small", "Classic", "Large"]):
                product_id += 1
                price = round(rng.uniform(3, 60), 3) if category != "Gift Cards" else float(name.split()[-1])
                active = 0 if product_id % 11 == 0 else 1
                deleted = stamp(datetime(2026, 6, 1) + timedelta(days=product_id)) if product_id % 17 == 0 else None
                created = stamp(START - timedelta(days=30))
                product_rows.append((product_id, f"{category[:3].upper()}-{product_id:04d}", f"{name} ({size})", category, price, active, created, created, deleted))

    db.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", product_rows)
    prices = {row[0]: row[4] for row in product_rows}

    order_rows, item_rows = [], []
    order_id = item_id = 0

    for user_id, *_rest in user_rows:
        is_test = _rest[5]
        count = rng.choice([0, 0, 0, 1, 1, 2, 3, 4, 6, 9, 14]) if not is_test else rng.choice([1, 3])

        for _ in range(count):
            order_id += 1
            placed = START + timedelta(seconds=rng.random() * span)
            status = pick(rng, STATUSES)
            refunded = None

            if status == "paid" and rng.random() < 0.07:
                refunded = stamp(placed + timedelta(days=rng.randint(1, 20)))

            deleted = stamp(placed + timedelta(days=2)) if rng.random() < 0.03 else None
            total = 0.0

            for _ in range(rng.choice([1, 1, 2, 2, 3, 4])):
                item_id += 1
                product = rng.randint(1, len(product_rows))
                quantity = rng.choice([1, 1, 1, 2, 2, 3, 5])
                total += prices[product] * quantity
                item_rows.append((item_id, order_id, product, quantity, prices[product], stamp(placed), stamp(placed)))

            address = laravel_encrypt(f"Block {rng.randint(1, 12)}, Street {rng.randint(1, 40)}, House {rng.randint(1, 200)}", key, rng)
            token = f"tok_{rng.randbytes(12).hex()}"
            order_rows.append((order_id, user_id, status, round(total, 3), "KWD", address, token, refunded, stamp(placed), stamp(placed), deleted))

    db.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", order_rows)
    db.executemany("INSERT INTO order_items VALUES (?, ?, ?, ?, ?, ?, ?)", item_rows)
    db.commit()
    db.close()


def app_key() -> bytes:
    value = os.environ.get(APP_KEY_ENV, "base64:" + base64.b64encode(b"orm-mcp-bench-fixed-demo-key-32b").decode())

    return base64.b64decode(value.removeprefix("base64:"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the benchmark shop database.")
    parser.add_argument("--out", type=Path, default=Path("data/shop.sqlite"))
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--users", type=int, default=2000)
    args = parser.parse_args()
    generate(args.out, app_key(), args.seed, args.users)
    db = sqlite3.connect(args.out)

    for table in ["users", "products", "orders", "order_items"]:
        print(f"{table}: {db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]}")


if __name__ == "__main__":
    main()

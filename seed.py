"""Create the tables, an admin account and a few sample products."""
import os
import secrets

from werkzeug.security import generate_password_hash

from db import connect, init_schema

SAMPLES = [
    ("Wireless Mouse", "Compact 2.4 GHz mouse.", 49900, 25),
    ("Mechanical Keyboard", "Blue switches, backlit.", 229900, 10),
    ("USB-C Hub", "HDMI, USB 3.0 and card reader.", 129900, 15),
    ("Laptop Stand", "Adjustable aluminium stand.", 89900, 20),
]


def main():
    init_schema()
    email = os.environ.get("ADMIN_EMAIL", "admin@example.com").lower()
    password = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(9)
    with connect() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email = %s", (email,)).fetchone():
            print(f"Admin {email} already exists.")
        else:
            conn.execute(
                "INSERT INTO users (name, email, password_hash, role) VALUES (%s, %s, %s, 'admin')",
                ("Admin", email, generate_password_hash(password)),
            )
            print(f"Admin created. Email: {email}  Password: {password}")
        if not conn.execute("SELECT 1 FROM products LIMIT 1").fetchone():
            for sample in SAMPLES:
                conn.execute(
                    "INSERT INTO products (name, description, price_paise, stock) VALUES (%s, %s, %s, %s)",
                    sample,
                )
            print("Sample products added.")


if __name__ == "__main__":
    main()

import os
import re
import secrets
from functools import wraps

import psycopg
from flask import Flask, jsonify, request, send_from_directory, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from db import connect

HERE = os.path.dirname(os.path.abspath(__file__))
# Allowed order status changes
NEXT = {
    "placed": ["confirmed", "cancelled"],
    "confirmed": ["shipped", "cancelled"],
    "shipped": ["delivered"],
    "delivered": [],
    "cancelled": [],
}

app = Flask(__name__, static_folder=None)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=64 * 1024,
)


class ApiError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status


@app.errorhandler(ApiError)
def api_error(e):
    return jsonify(error=e.message), e.status


@app.errorhandler(HTTPException)
def http_error(e):
    return jsonify(error=e.description), e.code


@app.before_request
def csrf_guard():
    # Other websites cannot send this custom header without CORS permission
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("X-Requested-With") != "store":
        raise ApiError("Missing request header", 403)


# ---------- helpers ----------
def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Send a JSON object")
    return data


def text(data, key, max_len, required=True):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value.strip()) > max_len or "\x00" in value:
        raise ApiError(f"Invalid {key}")
    value = value.strip()
    if required and not value:
        raise ApiError(f"{key} is required")
    return value


def number(data, key, low, high):
    value = data.get(key)
    if type(value) is not int or not low <= value <= high:
        raise ApiError(f"{key} must be a whole number from {low} to {high}")
    return value


def current_user(conn):
    if "uid" not in session:
        return None
    return conn.execute("SELECT id, name, email, role FROM users WHERE id = %s", (session["uid"],)).fetchone()


def require(role=None):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            with connect() as conn:
                user = current_user(conn)
                if not user:
                    raise ApiError("Please log in", 401)
                if role and user["role"] != role:
                    raise ApiError("Not allowed", 403)
                return view(conn, user, *args, **kwargs)
        return wrapper
    return decorator


# ---------- pages ----------
@app.get("/")
def index():
    return send_from_directory(HERE, "index.html")


@app.get("/app.js")
def script():
    return send_from_directory(HERE, "app.js")


@app.get("/style.css")
def style():
    return send_from_directory(HERE, "style.css")


# ---------- auth ----------
@app.post("/api/register")
def register():
    data = body()
    name = text(data, "name", 80)
    email = text(data, "email", 120).lower()
    password = data.get("password")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ApiError("Invalid email")
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        raise ApiError("Password must be 8 to 128 characters")
    try:
        with connect() as conn:
            user = conn.execute(
                "INSERT INTO users (name, email, password_hash) VALUES (%s, %s, %s) RETURNING id, name, email, role",
                (name, email, generate_password_hash(password)),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise ApiError("Email already registered", 409)
    session.clear()
    session["uid"] = user["id"]
    return jsonify(user), 201


@app.post("/api/login")
def login():
    data = body()
    email = text(data, "email", 120).lower()
    with connect() as conn:
        user = conn.execute("SELECT * FROM users WHERE email = %s", (email,)).fetchone()
    if not user or not check_password_hash(user["password_hash"], str(data.get("password", ""))):
        raise ApiError("Wrong email or password", 401)
    session.clear()
    session["uid"] = user["id"]
    return jsonify({k: user[k] for k in ("id", "name", "email", "role")})


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    with connect() as conn:
        return jsonify(user=current_user(conn))


# ---------- products ----------
def product_fields():
    data = body()
    image = text(data, "image_url", 500, required=False)
    if image and not image.startswith(("https://", "http://")):
        raise ApiError("Image URL must start with http:// or https://")
    return (
        text(data, "name", 120),
        text(data, "description", 1000, required=False),
        number(data, "price_paise", 1, 100_000_000),
        number(data, "stock", 0, 1_000_000),
        image,
    )


@app.get("/api/products")
def list_products():
    search = request.args.get("q", "")[:80].replace("\x00", "")
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, name, description, price_paise, stock, image_url FROM products "
            "WHERE active AND strpos(lower(name), lower(%s)) > 0 ORDER BY id",
            (search,),
        ) if search else conn.execute(
            "SELECT id, name, description, price_paise, stock, image_url FROM products WHERE active ORDER BY id"
        )
        return jsonify(rows.fetchall())


@app.post("/api/products")
@require("admin")
def create_product(conn, user):
    row = conn.execute(
        "INSERT INTO products (name, description, price_paise, stock, image_url) "
        "VALUES (%s, %s, %s, %s, %s) RETURNING *",
        product_fields(),
    ).fetchone()
    return jsonify(row), 201


@app.put("/api/products/<int:pid>")
@require("admin")
def update_product(conn, user, pid):
    row = conn.execute(
        "UPDATE products SET name = %s, description = %s, price_paise = %s, stock = %s, image_url = %s "
        "WHERE id = %s AND active RETURNING *",
        (*product_fields(), pid),
    ).fetchone()
    if not row:
        raise ApiError("Product not found", 404)
    return jsonify(row)


@app.delete("/api/products/<int:pid>")
@require("admin")
def delete_product(conn, user, pid):
    # Soft delete, so old orders still point at a real product
    if not conn.execute("UPDATE products SET active = FALSE WHERE id = %s AND active RETURNING id", (pid,)).fetchone():
        raise ApiError("Product not found", 404)
    conn.execute("DELETE FROM cart_items WHERE product_id = %s", (pid,))
    return jsonify(ok=True)


# ---------- cart ----------
def cart_for(conn, uid):
    items = conn.execute(
        "SELECT p.id AS product_id, p.name, p.price_paise, p.stock, c.quantity "
        "FROM cart_items c JOIN products p ON p.id = c.product_id WHERE c.user_id = %s ORDER BY p.id",
        (uid,),
    ).fetchall()
    return {"items": items, "total_paise": sum(i["price_paise"] * i["quantity"] for i in items)}


@app.get("/api/cart")
@require()
def get_cart(conn, user):
    return jsonify(cart_for(conn, user["id"]))


@app.put("/api/cart/<int:pid>")
@require()
def set_cart_item(conn, user, pid):
    quantity = number(body(), "quantity", 0, 100)
    if quantity == 0:
        conn.execute("DELETE FROM cart_items WHERE user_id = %s AND product_id = %s", (user["id"], pid))
    else:
        product = conn.execute("SELECT stock FROM products WHERE id = %s AND active", (pid,)).fetchone()
        if not product:
            raise ApiError("Product not found", 404)
        if quantity > product["stock"]:
            raise ApiError(f"Only {product['stock']} in stock", 409)
        conn.execute(
            "INSERT INTO cart_items (user_id, product_id, quantity) VALUES (%s, %s, %s) "
            "ON CONFLICT (user_id, product_id) DO UPDATE SET quantity = EXCLUDED.quantity",
            (user["id"], pid, quantity),
        )
    return jsonify(cart_for(conn, user["id"]))


# ---------- orders ----------
def with_details(conn, order):
    order["items"] = conn.execute(
        "SELECT product_id, name, price_paise, quantity FROM order_items WHERE order_id = %s ORDER BY product_id",
        (order["id"],),
    ).fetchall()
    order["history"] = conn.execute(
        "SELECT status, created_at FROM order_events WHERE order_id = %s ORDER BY id", (order["id"],)
    ).fetchall()
    order["next_statuses"] = NEXT[order["status"]]
    return order


def find_order(conn, user, oid, lock=False):
    order = conn.execute(
        "SELECT * FROM orders WHERE id = %s" + (" FOR UPDATE" if lock else ""), (oid,)
    ).fetchone()
    # Same answer for "missing" and "someone else's", so IDs cannot be probed
    if not order or (user["role"] != "admin" and order["user_id"] != user["id"]):
        raise ApiError("Order not found", 404)
    return order


def change_status(conn, order, status):
    if status not in NEXT[order["status"]]:
        raise ApiError(f"Cannot change {order['status']} to {status}", 409)
    if status == "cancelled":
        items = conn.execute(
            "SELECT product_id, quantity FROM order_items WHERE order_id = %s ORDER BY product_id", (order["id"],)
        ).fetchall()
        for item in items:
            conn.execute("UPDATE products SET stock = stock + %s WHERE id = %s", (item["quantity"], item["product_id"]))
    conn.execute("UPDATE orders SET status = %s WHERE id = %s", (status, order["id"]))
    conn.execute("INSERT INTO order_events (order_id, status) VALUES (%s, %s)", (order["id"], status))
    order["status"] = status


@app.post("/api/orders")
@require()
def checkout(conn, user):
    data = body()
    name = text(data, "name", 80)
    phone = text(data, "phone", 20)
    address = text(data, "address", 500)
    if not re.fullmatch(r"\+?[0-9 -]{7,20}", phone):
        raise ApiError("Invalid phone number")
    # FOR UPDATE locks the rows: no overselling and no double checkout
    items = conn.execute(
        "SELECT p.id, p.name, p.price_paise, p.stock, c.quantity FROM cart_items c "
        "JOIN products p ON p.id = c.product_id WHERE c.user_id = %s AND p.active ORDER BY p.id FOR UPDATE",
        (user["id"],),
    ).fetchall()
    if not items:
        raise ApiError("Your cart is empty")
    for item in items:
        if item["quantity"] > item["stock"]:
            raise ApiError(f"Only {item['stock']} of {item['name']} left", 409)
    total = sum(i["price_paise"] * i["quantity"] for i in items)
    order = conn.execute(
        "INSERT INTO orders (user_id, total_paise, ship_name, phone, address) "
        "VALUES (%s, %s, %s, %s, %s) RETURNING *",
        (user["id"], total, name, phone, address),
    ).fetchone()
    for item in items:
        conn.execute(
            "INSERT INTO order_items (order_id, product_id, name, price_paise, quantity) VALUES (%s, %s, %s, %s, %s)",
            (order["id"], item["id"], item["name"], item["price_paise"], item["quantity"]),
        )
        conn.execute("UPDATE products SET stock = stock - %s WHERE id = %s", (item["quantity"], item["id"]))
    conn.execute("INSERT INTO order_events (order_id, status) VALUES (%s, 'placed')", (order["id"],))
    conn.execute("DELETE FROM cart_items WHERE user_id = %s", (user["id"],))
    return jsonify(with_details(conn, order)), 201


@app.get("/api/orders")
@require()
def my_orders(conn, user):
    orders = conn.execute("SELECT * FROM orders WHERE user_id = %s ORDER BY id DESC", (user["id"],)).fetchall()
    return jsonify([with_details(conn, o) for o in orders])


@app.get("/api/admin/orders")
@require("admin")
def all_orders(conn, user):
    orders = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    return jsonify([with_details(conn, o) for o in orders])


@app.get("/api/orders/<int:oid>")
@require()
def one_order(conn, user, oid):
    return jsonify(with_details(conn, find_order(conn, user, oid)))


@app.post("/api/orders/<int:oid>/cancel")
@require()
def cancel_order(conn, user, oid):
    order = find_order(conn, user, oid, lock=True)
    if order["status"] != "placed":
        raise ApiError("Only orders that are not yet confirmed can be cancelled", 409)
    change_status(conn, order, "cancelled")
    return jsonify(with_details(conn, order))


@app.patch("/api/orders/<int:oid>/status")
@require("admin")
def set_status(conn, user, oid):
    status = text(body(), "status", 20)
    order = find_order(conn, user, oid, lock=True)
    change_status(conn, order, status)
    return jsonify(with_details(conn, order))


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5000)))

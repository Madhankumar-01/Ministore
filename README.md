# MiniStore: E-Commerce Web Application

A basic online store with product management and order tracking.

**Stack:** Python (Flask) REST API, PostgreSQL, plain HTML/CSS/JavaScript.

## Features
- Product catalog with search, cart, and checkout (cash on delivery)
- Login and registration with hashed passwords
- Roles: Admin and User
- Admin: add, edit and delete products; move orders through their statuses
- Order tracking with a timestamped history: placed, confirmed, shipped, delivered
- Cancelling an order returns its items to stock
- Row locking at checkout to prevent overselling

## Run it
Needs Python 3.10+ and PostgreSQL (or Docker).

```bash
docker compose up -d          # or create a "store" database and user yourself
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python seed.py                # prints the admin email and password once
python app.py                 # open http://localhost:5000
```

To use another database, set `DATABASE_URL`. To stay logged in across restarts,
set `SECRET_KEY`. To choose the admin login, set `ADMIN_EMAIL` and
`ADMIN_PASSWORD` before running `seed.py`.

This runs Flask's development server, meant for local use and demos.

## API
| Method | Path | Who |
|---|---|---|
| POST | /api/register, /api/login, /api/logout | anyone |
| GET | /api/me, /api/products?q= | anyone |
| POST, PUT, DELETE | /api/products, /api/products/{id} | admin |
| GET, PUT | /api/cart, /api/cart/{product_id} | logged in |
| GET, POST | /api/orders | logged in |
| GET | /api/orders/{id} | owner or admin |
| POST | /api/orders/{id}/cancel | owner or admin, while "placed" |
| GET | /api/admin/orders | admin |
| PATCH | /api/orders/{id}/status | admin |

Requests that change data need the header `X-Requested-With: store`.

## Tests
Use an empty throwaway database, because the tests erase it.

```bash
TEST_DATABASE_URL=postgresql://store:store@localhost:5432/store_test python test_app.py
```

import os

import psycopg
from psycopg.rows import dict_row

DEFAULT_URL = "postgresql://store:store@localhost:5432/store"


def connect():
    """Open a connection. Used as `with connect() as conn:` it commits on
    success, rolls back on error and closes."""
    return psycopg.connect(os.environ.get("DATABASE_URL", DEFAULT_URL), row_factory=dict_row)


def init_schema():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")
    with open(path) as f, connect() as conn:
        conn.execute(f.read())

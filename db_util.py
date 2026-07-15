import psycopg2

import config

_conn = None


class DatabaseError(Exception):
    """Raised when a database operation fails, so callers can distinguish
    infrastructure errors from genuinely empty query results."""


def get_db_connection():
    global _conn
    if _conn is not None and not _conn.closed:
        return _conn
    try:
        _conn = psycopg2.connect(
            dbname=config.DB_NAME,
            user=config.DB_USER,
            password=config.DB_PASSWORD,
            host=config.DB_HOST,
            port=config.DB_PORT,
        )
        return _conn
    except Exception as e:
        _conn = None
        raise DatabaseError(f"Error connecting to database: {e}") from e


def run_query(query, params=None, fetch=False):
    global _conn
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(query, params)
            if fetch:
                rows = cur.fetchall()
                conn.commit()
                return rows
        conn.commit()
        return True
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            _conn = None
        raise DatabaseError(f"Error executing query: {e}") from e


def run_transaction(statements):
    """Execute several (query, params) statements in a single transaction.

    All statements commit together or, on any error, roll back together.
    Returns True on success, raises DatabaseError on failure.
    """
    global _conn
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            for query, params in statements:
                cur.execute(query, params)
        conn.commit()
        return True
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            _conn = None
        raise DatabaseError(f"Error executing transaction: {e}") from e

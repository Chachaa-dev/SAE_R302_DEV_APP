import psycopg2
import psycopg2.extras
from datetime import datetime, timedelta

def connect_pg(host, port, dbname, user, password):
    return psycopg2.connect(
        host=host,
        port=port,
        dbname=dbname,
        user=user,
        password=password
    )

def cursor(con):
    return con.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

def now_dt():
    return datetime.utcnow()

def add_days(freq: str, base: datetime) -> datetime:
    if freq == "weekly":
        return base + timedelta(days=7)
    return base + timedelta(days=30)

def cents(euros: float) -> int:
    return int(round(euros * 100))

def euros(cents_value: int) -> float:
    return cents_value / 100.0

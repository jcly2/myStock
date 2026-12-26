"""DuckDB 저장소."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("MYSTOCK_DB", ROOT / "data" / "mystock.duckdb"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS stocks (
    code VARCHAR PRIMARY KEY, name VARCHAR, market VARCHAR, dept VARCHAR,
    is_spac BOOLEAN, is_preferred BOOLEAN, is_caution BOOLEAN
);
-- 매일의 전 종목 시세. 쌓아 두면 과거 시점의 상장 종목 목록이 된다.
CREATE TABLE IF NOT EXISTS snapshots (
    date DATE, code VARCHAR, name VARCHAR, market VARCHAR,
    open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, change DOUBLE,
    volume DOUBLE, amount DOUBLE, marcap DOUBLE, shares DOUBLE,
    PRIMARY KEY (date, code)
);
-- 수정주가 일봉
CREATE TABLE IF NOT EXISTS prices (
    code VARCHAR, date DATE,
    open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume DOUBLE,
    PRIMARY KEY (code, date)
);
CREATE TABLE IF NOT EXISTS fundamentals (
    date DATE, code VARCHAR, per DOUBLE, pbr DOUBLE, roe DOUBLE, foreign_ratio DOUBLE,
    PRIMARY KEY (date, code)
);
"""


@contextmanager
def connect(path: Path | None = None, read_only: bool = False):
    path = Path(path or DB_PATH)
    if not read_only:
        path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    try:
        if not read_only:
            con.execute(SCHEMA)
        yield con
    finally:
        con.close()


def upsert(con, table: str, df: pd.DataFrame) -> None:
    if df.empty:
        return
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
    names = ", ".join(cols)
    con.register("_incoming", df[cols])
    try:
        con.execute(f"INSERT OR REPLACE INTO {table} ({names}) SELECT {names} FROM _incoming")
    finally:
        con.unregister("_incoming")


def replace_prices(con, code: str, df: pd.DataFrame) -> None:
    """한 종목의 일봉을 통째로 교체한다 (수정주가가 바뀐 경우)."""
    con.execute("BEGIN")
    try:
        con.execute("DELETE FROM prices WHERE code = ?", [code])
        upsert(con, "prices", df.assign(code=code))
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise

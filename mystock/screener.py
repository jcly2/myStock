"""스크리닝용 표 생성과 필터."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from mystock.indicators import latest_metrics

LOOKBACK_DAYS = 600  # 달력 기준. 250거래일 수익률과 지표 계산에 충분한 길이


def build_table(con) -> pd.DataFrame:
    """종목당 한 줄. 시가총액은 억원, 거래대금은 억원 단위."""
    prices = con.execute(
        "SELECT code, date, open, high, low, close, volume FROM prices "
        "WHERE date >= (SELECT max(date) FROM prices) - CAST(? AS INTEGER) ORDER BY code, date",
        [LOOKBACK_DAYS],
    ).df()
    if prices.empty:
        return pd.DataFrame()
    rows = [{"code": code, **latest_metrics(g)} for code, g in prices.groupby("code", sort=False)]
    metrics = pd.DataFrame(rows)
    info = con.execute(
        """
        SELECT s.code, s.name, s.market, s.is_spac, s.is_preferred, s.is_caution,
               n.marcap / 1e8 AS marcap, f.per, f.pbr, f.roe, f.foreign_ratio
        FROM stocks s
        LEFT JOIN snapshots n ON n.code = s.code AND n.date = (SELECT max(date) FROM snapshots)
        LEFT JOIN fundamentals f ON f.code = s.code AND f.date = (SELECT max(date) FROM fundamentals)
        """
    ).df()
    table = info.merge(metrics, on="code")
    table["amount_20d"] /= 1e8
    # 최신 거래일까지 받지 못한 종목은 다른 종목과 비교할 수 없으므로 뺀다.
    table = table[table["date"] == table["date"].max()]
    return table.sort_values("marcap", ascending=False).reset_index(drop=True)


@dataclass
class Filters:
    markets: tuple[str, ...] = ("KOSPI", "KOSDAQ")
    exclude_spac: bool = True
    exclude_preferred: bool = True
    exclude_caution: bool = True
    marcap_min: float = 0  # 억원
    amount_min: float = 0  # 억원, 20일 평균
    per: tuple[float, float] | None = None
    pbr: tuple[float, float] | None = None
    roe_min: float | None = None
    rsi: tuple[float, float] | None = None
    ret_1m_min: float | None = None
    ret_3m_min: float | None = None
    from_high_min: float | None = None  # -5 = 52주 고가에서 5% 이내
    volume_ratio_min: float | None = None
    aligned: bool = False
    above_ma20: bool = False


def apply(table: pd.DataFrame, f: Filters) -> pd.DataFrame:
    """값이 없는(NaN) 종목은 해당 조건을 켰을 때 제외된다."""
    m = table["market"].isin(f.markets)
    m &= table["marcap"].fillna(0) >= f.marcap_min
    m &= table["amount_20d"].fillna(0) >= f.amount_min
    if f.exclude_spac:
        m &= ~table["is_spac"].astype(bool)
    if f.exclude_preferred:
        m &= ~table["is_preferred"].astype(bool)
    if f.exclude_caution:
        m &= ~table["is_caution"].astype(bool)
    for col, bounds in (("per", f.per), ("pbr", f.pbr), ("rsi14", f.rsi)):
        if bounds is not None:
            m &= table[col].between(*bounds)
    for col, floor in (
        ("roe", f.roe_min),
        ("ret_1m", f.ret_1m_min),
        ("ret_3m", f.ret_3m_min),
        ("from_high", f.from_high_min),
        ("volume_ratio", f.volume_ratio_min),
    ):
        if floor is not None:
            m &= table[col] >= floor
    if f.aligned:
        m &= table["aligned"].astype(bool)
    if f.above_ma20:
        m &= table["above_ma20"].astype(bool)
    return table[m].reset_index(drop=True)

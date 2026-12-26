"""기술적 지표."""
from __future__ import annotations

import pandas as pd

MA_WINDOWS = (5, 20, 60, 120)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder 방식 RSI. 가격 변동이 전혀 없으면 NaN."""
    diff = close.diff()
    gain = diff.clip(lower=0).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    loss = (-diff.clip(upper=0)).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    total = gain + loss
    return 100 * gain / total.where(total > 0)


def add_indicators(prices: pd.DataFrame) -> pd.DataFrame:
    """한 종목의 일봉(날짜 오름차순)에 이동평균과 RSI를 붙인다."""
    df = prices.copy()
    for n in MA_WINDOWS:
        df[f"ma{n}"] = df["close"].rolling(n).mean()
    df["rsi14"] = rsi(df["close"])
    return df


def latest_metrics(prices: pd.DataFrame) -> dict:
    """스크리닝에 쓰는 최신 시점 지표. 데이터가 모자라면 NaN."""
    df = add_indicators(prices)
    close, now = df["close"], df.iloc[-1]

    def ret(days: int) -> float:
        return (now["close"] / close.iloc[-1 - days] - 1) * 100 if len(df) > days else float("nan")

    year = df.tail(250)
    high, low = year["high"].max(), year["low"].min()
    prev_volume = df["volume"].iloc[-21:-1]
    average = prev_volume.mean() if len(prev_volume) == 20 else float("nan")
    mas = [now[f"ma{n}"] for n in MA_WINDOWS]
    return {
        "date": now["date"],
        "close": now["close"],
        "ret_1d": ret(1),
        "ret_1w": ret(5),
        "ret_1m": ret(20),
        "ret_3m": ret(60),
        "ret_6m": ret(120),
        "ret_1y": ret(250),
        "rsi14": now["rsi14"],
        "from_high": (now["close"] / high - 1) * 100,
        "from_low": (now["close"] / low - 1) * 100,
        "volume_ratio": now["volume"] / average if average and average > 0 else float("nan"),
        "amount_20d": (df["close"] * df["volume"]).tail(20).mean(),
        "aligned": all(a > b for a, b in zip(mas, mas[1:])),
        "above_ma20": bool(now["close"] > now["ma20"]),
        "days": len(df),
    }

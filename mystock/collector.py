"""일봉 수집.

- 처음 보는 종목: 전체 일봉을 내려받는다.
- 하루치만 비어 있는 종목: 전 종목 시세 한 번으로 이어 붙인다 (종목별 호출 없음).
- KRX 시세와 일봉 소스의 값이 다른 날: 섞이지 않도록 전체를 다시 받는다.
- 액면분할·권리락 등으로 기준가가 달라진 종목: 수정주가가 바뀌므로 전체를 다시 받는다.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import pandas as pd

from mystock import db
from mystock.source import MarketSource

REFERENCE_CODE = "005930"  # 거래일 판별용 (삼성전자)
MAX_CONSECUTIVE_FAILURES = 10


@dataclass
class SyncResult:
    date: pd.Timestamp
    appended: int = 0
    downloaded: int = 0
    up_to_date: int = 0
    failed: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def compare_reference(
    listing: pd.DataFrame, reference: pd.DataFrame, date: pd.Timestamp
) -> tuple[pd.Timestamp | None, str | None]:
    """직전 거래일과, KRX 시세와 일봉 소스의 차이를 돌려준다.

    일봉 소스는 거래소 통합(NXT 포함) 기준 등으로 KRX 정규장 값과 다를 수 있다.
    값이 다르면 두 소스를 한 종목의 일봉에 섞지 않도록 차이를 알린다.
    """
    past = reference.loc[reference["date"] < date, "date"]
    prev = pd.Timestamp(past.max()) if len(past) else None
    krx = listing[listing["code"] == REFERENCE_CODE]
    day = reference[reference["date"] == date]
    if krx.empty or day.empty:
        return prev, f"일봉 소스에 {date:%Y-%m-%d} 값이 아직 없습니다"
    names = {"open": "시가", "high": "고가", "low": "저가", "close": "종가"}
    diffs = [
        f"{label} KRX {krx.iloc[0][col]:,.0f} / 일봉 {day.iloc[0][col]:,.0f}"
        for col, label in names.items()
        if krx.iloc[0][col] != day.iloc[0][col]
    ]
    return prev, ", ".join(diffs) or None


def sync(
    con,
    source: MarketSource,
    top: int | None = None,
    delay: float = 0.3,
    progress: Callable[[list[str]], object] = lambda x: x,
) -> SyncResult:
    listing = source.listing()
    date = source.trading_date()
    reference = source.daily_prices(REFERENCE_CODE)
    if reference.empty:
        raise RuntimeError("일봉 데이터를 받지 못했습니다. 잠시 후 다시 시도하세요.")
    prev_date, mismatch = compare_reference(listing, reference, date)
    result = SyncResult(date=date)
    if mismatch:
        result.warnings.append(
            f"KRX 시세와 일봉 값이 달라 모든 종목의 일봉을 새로 받습니다. (삼성전자 {mismatch})"
        )
    if not getattr(source, "admin_list_ok", True):
        result.warnings.append("코스피 관리종목 목록을 받지 못해 주의 종목 표시가 빠질 수 있습니다.")

    con.execute("BEGIN")
    try:
        con.execute("DELETE FROM stocks")
        db.upsert(con, "stocks", listing)
        db.upsert(con, "snapshots", listing.assign(date=date))
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise

    try:
        db.upsert(con, "fundamentals", source.fundamentals().assign(date=date))
    except Exception as e:
        result.warnings.append(f"PER·PBR 수집 실패: {e}")

    target = listing.sort_values("marcap", ascending=False)
    if top:
        target = target.head(top)
    last = con.execute(
        "SELECT code, date AS last_date, close AS last_close FROM prices "
        "QUALIFY row_number() OVER (PARTITION BY code ORDER BY date DESC) = 1"
    ).df()
    last["last_date"] = pd.to_datetime(last["last_date"])
    target = target.merge(last, on="code", how="left")

    done = target["last_date"] >= date
    base_price = target["close"] - target["change"]
    appendable = ~done & (target["last_date"] == prev_date) & (base_price == target["last_close"])
    if mismatch:
        appendable[:] = False
    result.up_to_date = int(done.sum())
    if appendable.any():
        db.upsert(con, "prices", target[appendable].assign(date=date))
        result.appended = int(appendable.sum())

    streak = 0
    for code in progress(target.loc[~done & ~appendable, "code"].tolist()):
        try:
            prices = source.daily_prices(code)
            prices = prices[prices["date"] <= date]  # 장중에 받은 미확정 봉은 버린다
            if prices.empty:
                raise ValueError("일봉 데이터 없음")
            db.replace_prices(con, code, prices)
            result.downloaded += 1
            streak = 0
        except ValueError as e:
            result.failed[code] = str(e)
        except Exception as e:
            result.failed[code] = f"{type(e).__name__}: {e}"
            streak += 1
            if streak >= MAX_CONSECUTIVE_FAILURES:
                result.warnings.append(
                    f"연속 {streak}회 실패해 중단했습니다. 다시 실행하면 이어서 받습니다."
                )
                break
        time.sleep(delay)
    return result

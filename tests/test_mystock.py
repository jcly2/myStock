import time

import numpy as np
import pandas as pd
import pytest

from mystock import db
from mystock.collector import sync
from mystock.indicators import latest_metrics, rsi
from mystock.screener import Filters, apply, build_table
from mystock.source import fill_halted
from mystock.updater import BackgroundUpdate, update

DATES = pd.bdate_range("2025-01-02", periods=300)


def make_prices(seed: int, n: int = 300) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = (10000 * np.exp(np.cumsum(rng.normal(0, 0.02, 300)))).round()[:n]
    return pd.DataFrame({
        "date": DATES[:n], "open": close, "high": close + 100, "low": close - 100,
        "close": close, "volume": rng.integers(1000, 9000, 300)[:n].astype(float),
    })


class FakeSource:
    """n번째 거래일까지 열린 가상의 시장."""

    def __init__(self, n: int):
        self.n = n
        self.data = {c: make_prices(i) for i, c in enumerate(["005930", "000660", "000665"])}
        self.calls: list[str] = []
        self.break_after: int | None = None

    def trading_date(self):
        return DATES[self.n - 1]

    def daily_prices(self, code):
        self.calls.append(code)
        if self.break_after is not None and len(self.calls) > self.break_after:
            raise ConnectionError("down")
        return self.data[code].head(self.n).copy()

    def listing(self):
        rows = []
        for i, (code, p) in enumerate(self.data.items()):
            cur, prev = p.iloc[self.n - 1], p.iloc[self.n - 2]
            rows.append({
                "code": code, "name": code, "market": "KOSPI", "dept": "", "is_spac": False,
                "is_preferred": not code.endswith("0"), "is_caution": False,
                **{c: cur[c] for c in ("open", "high", "low", "close", "volume")},
                "change": cur["close"] - prev["close"], "amount": 1e9,
                "marcap": (10 - i) * 1e11, "shares": 1e6,
            })
        return pd.DataFrame(rows)

    def fundamentals(self):
        return pd.DataFrame({"code": ["005930", "000660"], "per": [8.0, np.nan], "pbr": [1.0, 2.0],
                             "roe": [12.0, 5.0], "foreign_ratio": [50.0, 40.0]})


@pytest.fixture
def con(tmp_path):
    with db.connect(tmp_path / "t.duckdb") as c:
        yield c


def stored(con, code):
    return con.execute("SELECT close FROM prices WHERE code=? ORDER BY date", [code]).df()["close"].tolist()


def test_first_sync_then_rerun_is_noop(con):
    src = FakeSource(299)
    r = sync(con, src, delay=0)
    assert (r.downloaded, r.appended, r.failed) == (3, 0, {})
    r = sync(con, src, delay=0)
    assert (r.downloaded, r.up_to_date) == (0, 3)


def test_next_day_appends_without_per_stock_calls(con):
    src = FakeSource(299)
    sync(con, src, delay=0)
    src.n, src.calls = 300, []
    r = sync(con, src, delay=0)
    assert r.appended == 3 and src.calls == ["005930"]
    assert stored(con, "000660") == src.data["000660"]["close"].tolist()


def test_split_triggers_full_redownload(con):
    src = FakeSource(299)
    sync(con, src, delay=0)
    cols = ["open", "high", "low", "close"]
    src.data["000660"][cols] = src.data["000660"][cols] / 5
    src.n = 300
    r = sync(con, src, delay=0)
    assert (r.appended, r.downloaded) == (2, 1)
    assert stored(con, "000660") == src.data["000660"]["close"].tolist()


def test_missed_days_are_filled(con):
    src = FakeSource(290)
    sync(con, src, delay=0)
    src.n = 300
    assert sync(con, src, delay=0).downloaded == 3
    assert len(stored(con, "000665")) == 300


def test_unfinished_bar_is_dropped(con):
    src = FakeSource(299)
    listing = src.listing()
    src.trading_date = lambda: DATES[298]
    src.listing = lambda: listing  # 전 종목 시세는 어제, 일봉은 오늘 장중까지
    src.n = 300
    r = sync(con, src, delay=0)
    assert r.date == DATES[298] and len(stored(con, "005930")) == 299


def test_failure_is_reported_and_resumable(con):
    src = FakeSource(300)
    src.break_after = 2
    r = sync(con, src, delay=0)
    assert r.downloaded == 1 and len(r.failed) == 2
    src.break_after = None
    r = sync(con, src, delay=0)
    assert (r.up_to_date, r.downloaded) == (1, 2)


def test_source_mismatch_downloads_instead_of_mixing(con):
    """일봉 소스의 고가가 KRX와 달라도 수집되고, 두 소스가 섞이지 않는다."""
    src = FakeSource(299)
    listing = src.listing
    src.listing = lambda: listing().assign(high=lambda d: d["high"] - 50)
    r = sync(con, src, delay=0)
    assert r.downloaded == 3 and "고가" in r.warnings[0]
    src.n = 300
    r = sync(con, src, delay=0)
    assert (r.appended, r.downloaded) == (0, 3)
    high = con.execute("SELECT high FROM prices WHERE code='000660' ORDER BY date").df()["high"]
    assert high.tolist() == src.data["000660"]["high"].tolist()


def test_rsi_bounds():
    up = pd.Series(range(1, 40), dtype=float)
    assert rsi(up).iloc[-1] == 100
    assert rsi(-up).iloc[-1] == 0
    assert pd.isna(rsi(pd.Series([5.0] * 40)).iloc[-1])


def test_metrics_values():
    p = make_prices(1)
    m = latest_metrics(p)
    assert m["ret_1m"] == pytest.approx((p.close.iloc[-1] / p.close.iloc[-21] - 1) * 100)
    assert m["volume_ratio"] == pytest.approx(p.volume.iloc[-1] / p.volume.iloc[-21:-1].mean())
    short = latest_metrics(p.head(3))
    assert pd.isna(short["ret_1m"]) and not short["aligned"]


def test_halted_day_filled_with_close():
    df = pd.DataFrame({"open": [0], "high": [0], "low": [0], "close": [500]})
    assert fill_halted(df).iloc[0].tolist() == [500, 500, 500, 500]


def test_screener(con):
    sync(con, FakeSource(300), delay=0)
    t = build_table(con)
    assert t["marcap"].tolist() == [10000, 9000, 8000]
    assert apply(t, Filters())["code"].tolist() == ["005930", "000660"]
    assert len(apply(t, Filters(exclude_preferred=False))) == 3
    assert apply(t, Filters(per=(0, 10)))["code"].tolist() == ["005930"]
    assert apply(t, Filters(marcap_min=9500))["code"].tolist() == ["005930"]


def test_update_publishes_and_resumes(tmp_path):
    path = tmp_path / "m.duckdb"
    src = FakeSource(299)
    assert update(src, path, delay=0).downloaded == 3
    with db.connect(path, read_only=True):  # 화면이 읽는 동안에도 갱신된다
        src.n = 300
        assert update(src, path, delay=0).appended == 3
    assert [p.name for p in tmp_path.iterdir()] == ["m.duckdb"]


def test_failed_update_keeps_existing_data(tmp_path):
    path = tmp_path / "m.duckdb"
    src = FakeSource(300)
    update(src, path, delay=0)
    src.break_after = 0
    with pytest.raises(ConnectionError):
        update(src, path, delay=0)
    with db.connect(path, read_only=True) as c:
        assert len(stored(c, "005930")) == 300


def test_failed_first_update_creates_no_database(tmp_path):
    src = FakeSource(300)
    src.break_after = 0
    with pytest.raises(ConnectionError):
        update(src, tmp_path / "m.duckdb", delay=0)
    assert not (tmp_path / "m.duckdb").exists()


def test_background_update_marks_running(tmp_path, monkeypatch):
    """전용 창은 이 표시를 보고 닫기 전에 확인한다."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "m.duckdb")
    src = FakeSource(300)
    seen = []
    prices = src.daily_prices
    src.daily_prices = lambda code: seen.append((tmp_path / "updating").exists()) or prices(code)
    job = BackgroundUpdate()
    assert job.start(source=src, delay=0)
    while job.running:
        time.sleep(0.01)
    assert job.error is None and seen and all(seen)
    assert not (tmp_path / "updating").exists()

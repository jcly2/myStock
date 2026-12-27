import pandas as pd
import pytest
from FinanceDataReader.naver import snap

from mystock import db, settings
from mystock.source import FdrSource

COLS = ["2022/12<br>(IFRS연결)", "2023/12<br>(IFRS연결)", "2024/12<br>(IFRS연결)", "2025/12<br>(IFRS연결)",
        "2026/12(E)<br>(IFRS연결)", "2027/12(E)<br>(IFRS연결)"]


def page(label="ROE(%)", values=("17.07", "", "9.03", "-3.20", "20.1", "21.0")):
    head = "".join(f"<th>{c}</th>" for c in COLS)
    body = "".join(f"<td>{v}</td>" for v in values)
    sales = "".join("<td>1,000</td>" for _ in COLS)
    return (f"<table><tr><td>x</td></tr></table><table><thead><tr><th rowspan=2>주요재무정보</th>"
            f"<th colspan={len(COLS)}>연간</th></tr><tr>{head}</tr></thead><tbody>"
            f"<tr><th>매출액</th>{sales}</tr><tr><th>{label}</th>{body}</tr></tbody></table>")


@pytest.fixture
def naver(monkeypatch):
    urls = []

    def install(html):
        class R:
            def __init__(self, text):
                self.text = text

        def get(url, **kw):
            urls.append(url)
            return R(html if "cF1001" in url else "encparam: 'abc'")
        monkeypatch.setattr(snap.requests, "get", get)
        return urls
    return install


def test_drops_estimates_and_keeps_gaps(naver):
    urls = naver(page())
    roe = FdrSource().roe_history("005935", today=pd.Timestamp("2026-12-27"))
    assert roe == {2022: 17.07, 2023: None, 2024: 9.03, 2025: -3.2}
    assert "cmp_cd=005930" in urls[-1]  # 우선주는 보통주로


@pytest.mark.parametrize("today, last", [("2027-01-10", 2025), ("2027-04-05", 2026)])
def test_estimate_of_year_just_ended_is_hidden(naver, today, last):
    naver(page())
    assert max(FdrSource().roe_history("005930", today=pd.Timestamp(today))) == last


def test_no_roe_row_or_values(naver):
    naver(page(label="ROA(%)"))
    assert FdrSource().roe_history("005930") == {}
    naver(page(values=[""] * 6))
    assert FdrSource().roe_history("005930") == {}


def test_settings_survive_restart_and_corruption(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "m.duckdb")
    settings.save(roe_source="dart")
    assert settings.load() == {"roe_source": "dart"}
    (tmp_path / "settings.json").write_text("{broken")
    assert settings.load() == {}

import io
import json
import zipfile
from datetime import date

import pytest
import requests

from mystock import dart, db

KEY = "k" * 40


def row(sheet, account, name, *amounts):
    fields = ("thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount")
    return {"sj_div": sheet, "account_id": account, "account_nm": name, **dict(zip(fields, amounts))}


class Response:
    status_code = 200

    def __init__(self, body):
        self.content = body if isinstance(body, bytes) else json.dumps(body).encode()

    def json(self):
        return json.loads(self.content)


class FakeDart:
    """순이익 = (연도-2000)*10, 자본 = 연도별 1000씩 증가. first년도부터 공시."""

    def __init__(self, first=2010, last=2025, basis="CFS"):
        self.first, self.last, self.basis, self.calls = first, last, basis, []

    def get(self, url, params, timeout):
        self.calls.append(params)
        if url.endswith("corpCode.xml"):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("CORPCODE.xml", "<result><list><corp_code>00126380</corp_code>"
                           "<stock_code>005930</stock_code></list><list><corp_code>1</corp_code>"
                           "<stock_code> </stock_code></list></result>")
            return Response(buf.getvalue())
        y = int(params["bsns_year"])
        if not self.first <= y <= self.last or params["fs_div"] != self.basis:
            return Response({"status": "013", "message": "없음"})
        ys = [v for v in (y, y - 1, y - 2)]
        ni = [str((v - 2000) * 10) for v in ys]
        eq = [f"{(v - 2000) * 1000:,}" for v in ys]
        return Response({"status": "000", "list": [
            row("BS", "ifrs-full_Equity", "자본총계", "9", "9", "9"),
            row("BS", "ifrs-full_EquityAttributableToOwnersOfParent", "지배", *eq),
            row("CIS", "ifrs-full_ProfitLoss", "당기순이익", "9", "9", "9"),
            row("CIS", "ifrs-full_ProfitLossAttributableToOwnersOfParent", "지배", *ni),
            row("SCE", "ifrs-full_ProfitLossAttributableToOwnersOfParent", "변동", "1", "1", "1"),
        ]})


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "m.duckdb")

    def install(**kw):
        f = FakeDart(**kw)
        monkeypatch.setattr(dart.requests, "get", f.get)
        return f
    return install


def expected(y):
    return (y - 2000) * 10 / (((y - 2000) + (y - 2001)) * 1000 / 2) * 100


def test_ten_years_in_four_reports(fake):
    f = fake()
    roe = dart.roe_history("005930", KEY, today=date(2026, 12, 27))
    assert list(roe) == list(range(2016, 2026))
    assert all(roe[y] == pytest.approx(expected(y)) for y in roe)
    assert [c["bsns_year"] for c in f.calls if "bsns_year" in c] == ["2025", "2022", "2019", "2016"]


def test_report_not_filed_yet_uses_previous_year(fake):
    fake(last=2024)
    roe = dart.roe_history("005930", KEY, today=date(2026, 1, 15))
    assert list(roe)[-1] == 2024 and roe[2024] == pytest.approx(expected(2024))


def test_recent_listing_leaves_blanks_and_preferred_maps_to_common(fake):
    fake(first=2022)
    roe = dart.roe_history("005935", KEY, today=date(2026, 12, 27))
    assert roe[2019] is None and roe[2021] == pytest.approx(expected(2021))
    assert roe[2020] == pytest.approx(20 * 10 / 20000 * 100)  # 전년 자본이 없으면 기말 자본


def test_separate_statement_when_no_consolidated(fake):
    fake(basis="OFS")
    assert dart.roe_history("005930", KEY, today=date(2026, 12, 27))[2025] == pytest.approx(expected(2025))


def test_accounts_without_standard_code():
    rows = [row("BS", "-표준계정코드 미사용-", "자본 총계", "1000"),
            row("IS", "-표준계정코드 미사용-", "Ⅷ. 당기순이익(손실)", "-50")]
    y = dart.parse_report(rows, 2025, "OFS")[2025]
    assert (y.income, y.equity) == (-50, 1000)


def test_capital_impairment_is_blank():
    data = {2024: dart.Year(-10, 100, "CFS"), 2025: dart.Year(-300, -200, "CFS")}
    assert dart.roe_by_year(data, 2025, 2) == {2024: -10.0, 2025: None}


def test_errors_never_contain_key(fake, monkeypatch):
    fake()

    def down(url, params, timeout):
        raise requests.ConnectionError(f"{url}?crtfc_key={params['crtfc_key']}")
    monkeypatch.setattr(dart.requests, "get", down)
    with pytest.raises(dart.DartError) as e:
        dart.roe_history("005930", KEY)
    assert KEY not in str(e.value) and e.value.__cause__ is None


def test_invalid_key_message(fake, monkeypatch):
    fake()
    body = "<result><status>010</status><message>x</message></result>".encode()
    monkeypatch.setattr(dart.requests, "get", lambda *a, **k: Response(body))
    with pytest.raises(dart.DartError, match="등록되지 않은"):
        dart.roe_history("005930", KEY)


def test_key_roundtrip(fake):
    with pytest.raises(dart.DartError):
        dart.save_key("short")
    dart.save_key(f" {KEY} ")
    assert dart.load_key() == KEY

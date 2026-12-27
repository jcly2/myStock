"""금융감독원 OpenDART: 사업보고서로 계산하는 연도별 ROE.

ROE = 지배주주 순이익 / 지배주주 자본의 기초·기말 평균. 지배주주 항목이 없으면 전체 순이익과
자본총계를 쓴다. 연결재무제표가 우선이고, 없으면 별도재무제표를 쓴다.
"""
from __future__ import annotations

import io
import json
import re
import time
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from xml.etree import ElementTree

import requests

from mystock import db

BASE = "https://opendart.fss.or.kr/api"
FIRST_YEAR = 2015  # OpenDART가 재무제표를 제공하는 첫 사업연도
ANNUAL_REPORT = "11011"
CORP_CODE_DAYS = 30
NO_DATA = "013"
ERRORS = {
    "010": "등록되지 않은 인증키입니다. 키를 다시 확인해 주세요.",
    "011": "사용할 수 없는 인증키입니다. OpenDART에서 키 상태를 확인해 주세요.",
    "012": "이 PC의 IP에서는 쓸 수 없는 인증키입니다.",
    "020": "OpenDART의 하루 요청 한도를 넘었습니다. 내일 다시 시도해 주세요.",
    "800": "OpenDART가 점검 중입니다. 잠시 후 다시 시도해 주세요.",
}


class DartError(Exception):
    """화면에 그대로 보여 줄 수 있는 오류. 인증키가 든 주소는 절대 담지 않는다."""


# ---------------------------------------------------------------------- 인증키

def _key_file() -> Path:
    return db.DB_PATH.parent / "dart_key.txt"


def load_key() -> str | None:
    try:
        return _key_file().read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def save_key(key: str) -> None:
    key = key.strip()
    if not re.fullmatch(r"[0-9a-zA-Z]{40}", key):
        raise DartError("인증키는 영문과 숫자 40자리입니다.")
    _key_file().parent.mkdir(parents=True, exist_ok=True)
    _key_file().write_text(key, encoding="utf-8")


# ------------------------------------------------------------------------ 요청

def _get(path: str, key: str, **params) -> requests.Response:
    try:
        r = requests.get(f"{BASE}/{path}", params={"crtfc_key": key, **params}, timeout=30)
    except requests.RequestException:
        # 원래 예외 문구에는 인증키가 든 주소가 들어 있어 이어 붙이지 않는다
        raise DartError("OpenDART에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.") from None
    if r.status_code != 200:
        raise DartError(f"OpenDART가 오류를 돌려줬습니다 (HTTP {r.status_code}).")
    return r


def _fail(status: str | None, text: str | None) -> None:
    raise DartError(ERRORS.get(status or "", f"OpenDART 오류 {status}: {text}"))


def _corp_codes(key: str) -> dict[str, str]:
    """종목코드 → DART 고유번호. 파일이 커서 한 달 동안 보관해 쓴다."""
    cache = db.DB_PATH.parent / "dart_corp.json"
    try:
        if time.time() - cache.stat().st_mtime < CORP_CODE_DAYS * 86400:
            return json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    body = _get("corpCode.xml", key).content
    if not zipfile.is_zipfile(io.BytesIO(body)):  # 오류일 때는 ZIP 대신 XML이 온다
        try:
            root = ElementTree.fromstring(body)
        except ElementTree.ParseError:
            raise DartError("OpenDART 응답을 읽지 못했습니다.") from None
        _fail(root.findtext("status"), root.findtext("message"))
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        root = ElementTree.fromstring(z.read(z.namelist()[0]))
    codes = {}
    for item in root.iter("list"):
        stock = (item.findtext("stock_code") or "").strip()
        if stock:
            codes[stock] = (item.findtext("corp_code") or "").strip()
    cache.write_text(json.dumps(codes), encoding="utf-8")
    return codes


def _statement(key: str, corp: str, year: int, basis: str) -> list[dict]:
    data = _get("fnlttSinglAcntAll.json", key, corp_code=corp, bsns_year=str(year),
                reprt_code=ANNUAL_REPORT, fs_div=basis).json()
    status = data.get("status")
    if status == NO_DATA:
        return []
    if status != "000":
        _fail(status, data.get("message"))
    return data.get("list", [])


# ------------------------------------------------------------------- ROE 계산

@dataclass
class Year:
    income: float
    equity: float
    basis: str  # CFS 연결, OFS 별도


def _amount(value: str | None) -> float | None:
    try:
        return float((value or "").replace(",", ""))
    except ValueError:
        return None


def _find(rows: list[dict], sheets: tuple[str, ...], account: str, name: str | None) -> dict | None:
    """표준계정코드로 찾고, 코드를 쓰지 않은 회사는 계정명으로 찾는다."""
    rows = [r for r in rows if r.get("sj_div") in sheets]
    for r in rows:
        if re.fullmatch(rf"ifrs(-full)?_{account}", r.get("account_id") or ""):
            return r
    if name:
        for r in rows:
            if re.match(name, re.sub(r"[\s\dⅠ-Ⅻ.()]", "", r.get("account_nm") or "")):
                return r
    return None


def parse_report(rows: list[dict], year: int, basis: str) -> dict[int, Year]:
    """사업보고서 하나에서 당기·전기·전전기 값을 꺼낸다."""
    income_sheets = ("IS", "CIS")
    pairs = [
        (_find(rows, income_sheets, "ProfitLossAttributableToOwnersOfParent", None),
         _find(rows, ("BS",), "EquityAttributableToOwnersOfParent", None)),
        (_find(rows, income_sheets, "ProfitLoss", r"(연결)?당기순(이익|손익|손실)"),
         _find(rows, ("BS",), "Equity", r"자본총계")),
    ]
    out: dict[int, Year] = {}
    for income, equity in pairs:  # 순이익과 자본은 반드시 같은 기준끼리 짝짓는다
        if not income or not equity:
            continue
        for back, field in enumerate(("thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount")):
            i, e = _amount(income.get(field)), _amount(equity.get(field))
            if i is not None and e is not None:
                out.setdefault(year - back, Year(i, e, basis))
        if out:
            break
    return out


def roe_by_year(data: dict[int, Year], last: int, count: int) -> dict[int, float | None]:
    """값이 없거나 자본잠식이면 None."""
    out: dict[int, float | None] = {}
    for y in range(last - count + 1, last + 1):
        now, prev = data.get(y), data.get(y - 1)
        out[y] = None
        if now is None or now.equity <= 0:
            continue
        base = now.equity
        if prev and prev.basis == now.basis:
            base = (now.equity + prev.equity) / 2
        if base > 0:
            out[y] = now.income / base * 100
    return out


def roe_history(code: str, key: str, count: int = 10, today: date | None = None) -> dict[int, float | None]:
    codes = _corp_codes(key)
    corp = codes.get(code) or codes.get(code[:5] + "0")  # 우선주는 보통주의 회사로 찾는다
    if not corp:
        raise DartError("OpenDART에 등록되지 않은 종목입니다.")

    def report(year: int) -> dict[int, Year]:
        for basis in ("CFS", "OFS"):
            found = parse_report(_statement(key, corp, year, basis), year, basis)
            if found:
                return found
        return {}

    # 사업보고서는 이듬해 3월 무렵 나오므로, 아직 없으면 한 해 전을 최신으로 본다.
    last = (today or date.today()).year - 1
    data = report(last)
    if not data:
        last -= 1
        data = report(last)
    misses = 0
    # 보고서 하나에 3년치가 있어 대개 네 번이면 끝난다. 첫해의 평균 자본을 위해 한 해 더 받는다.
    for y in range(last, max(last - count, FIRST_YEAR) - 1, -1):
        if y in data:
            continue
        older = report(y)
        misses = 0 if older else misses + 1
        if misses == 2:  # 상장 전이라 더 과거에도 없다
            break
        for k, v in older.items():
            data.setdefault(k, v)  # 겹치는 해는 나중에 고쳐 공시한 값을 쓴다
    if not data:
        raise DartError("OpenDART에서 이 종목의 사업보고서 재무제표를 찾지 못했습니다.")
    return roe_by_year(data, last, count)

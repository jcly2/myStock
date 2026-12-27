"""외부 데이터 소스. 나중에 증권사 API로 바꿀 때는 이 파일만 교체한다."""
from __future__ import annotations

from typing import Protocol

import pandas as pd

KRX_DATE_URL = (
    "http://data.krx.co.kr/comm/bldAttendant/executeForResourceBundle.cmd"
    "?baseName=krx.mdc.i18n.component&key=B128.bld"
)
KRX_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://data.krx.co.kr/contents/MDC/MDI/outerLoader/index.cmd",
}
SETTLE_DAYS = 90  # 결산 후 사업보고서가 나오기까지의 기간
PRICE_COLUMNS = ["date", "open", "high", "low", "close", "volume"]


class MarketSource(Protocol):
    def trading_date(self) -> pd.Timestamp: ...
    def listing(self) -> pd.DataFrame: ...
    def daily_prices(self, code: str) -> pd.DataFrame: ...
    def fundamentals(self) -> pd.DataFrame: ...
    def investors(self, code: str, count: int = 60) -> pd.DataFrame: ...


def fill_halted(df: pd.DataFrame) -> pd.DataFrame:
    """거래정지일은 시가·고가·저가가 0으로 온다. 종가로 채워 지표 왜곡을 막는다."""
    df = df.copy()
    for col in ("open", "high", "low"):
        df[col] = df[col].where(df[col] > 0, df["close"])
    return df


class FdrSource:
    """FinanceDataReader 기반 구현 (KRX 캐시 + 네이버 금융)."""

    def trading_date(self) -> pd.Timestamp:
        """listing()이 담고 있는 거래일. FDR이 목록을 고를 때 쓰는 KRX 값과 같다."""
        import requests

        try:
            r = requests.get(KRX_DATE_URL, headers=KRX_HEADERS, timeout=20)
            r.raise_for_status()
            value = r.json()["result"]["output"][0]["max_work_dt"]
            return pd.to_datetime(value, format="%Y%m%d")
        except Exception as e:
            raise RuntimeError("KRX에서 최근 거래일을 받지 못했습니다. 잠시 후 다시 시도하세요.") from e

    def listing(self) -> pd.DataFrame:
        """가장 최근 거래일의 코스피·코스닥 전 종목 시세."""
        import FinanceDataReader as fdr

        try:
            raw = fdr.StockListing("KRX")
        except Exception as e:
            raise RuntimeError(
                "전 종목 시세를 받지 못했습니다. 인터넷 연결을 확인하고, "
                "장 마감 직후라면 잠시 후 다시 시도하세요."
            ) from e
        raw = raw[raw["MarketId"].isin(["STK", "KSQ"])]
        dept = raw["Dept"].fillna("").astype(str)
        df = pd.DataFrame(
            {
                "code": raw["Code"].astype(str),
                "name": raw["Name"].astype(str),
                "market": raw["MarketId"].map({"STK": "KOSPI", "KSQ": "KOSDAQ"}),
                "dept": dept,
                "open": raw["Open"],
                "high": raw["High"],
                "low": raw["Low"],
                "close": raw["Close"],
                "change": raw["Changes"],
                "volume": raw["Volume"],
                "amount": raw["Amount"],
                "marcap": raw["Marcap"],
                "shares": raw["Stocks"],
            }
        )
        df["is_spac"] = dept.str.contains("SPAC") | df["name"].str.contains("스팩")
        df["is_preferred"] = ~df["code"].str.endswith("0")
        df["is_caution"] = dept.str.contains("관리종목|투자주의환기")
        # 코스피는 소속부로 관리종목을 알 수 없어 별도 목록으로 보완한다.
        self.admin_list_ok = True
        try:
            admin = fdr.StockListing("KRX-ADMIN")
            codes = admin["Symbol"].astype(str).str.zfill(6)
            df["is_caution"] |= df["code"].isin(codes)
        except Exception:  # 목록을 못 받아도 수집은 계속한다
            self.admin_list_ok = False
        return fill_halted(pd.DataFrame(df)).reset_index(drop=True)

    def daily_prices(self, code: str) -> pd.DataFrame:
        """수정주가 일봉. 네이버는 최근 3,000거래일까지만 제공한다."""
        import FinanceDataReader as fdr

        # 'NAVER:'를 붙여 새 형식의 종목코드도 항상 네이버에서 받는다.
        raw = fdr.DataReader(f"NAVER:{code}")
        if raw.empty:
            return pd.DataFrame(columns=PRICE_COLUMNS)
        df = raw.rename_axis("date").reset_index()
        df.columns = [str(c).lower() for c in df.columns]
        return fill_halted(df[PRICE_COLUMNS])

    def fundamentals(self) -> pd.DataFrame:
        """전 종목의 현재 PER·PBR·ROE. 과거 시점 값이 아니므로 백테스트에 쓰면 안 된다."""
        from FinanceDataReader.naver import snap

        raw = snap.marcap("KRX", verbose=0)
        return pd.DataFrame(
            {
                "code": raw["종목코드"].astype(str),
                "per": pd.to_numeric(raw["PER"], errors="coerce"),
                "pbr": pd.to_numeric(raw["PBR"], errors="coerce"),
                "roe": pd.to_numeric(raw["ROE"], errors="coerce") * 100,  # %
                "foreign_ratio": pd.to_numeric(raw["외국인비율"], errors="coerce"),
            }
        )

    def investors(self, code: str, count: int = 60) -> pd.DataFrame:
        from FinanceDataReader.naver import snap

        return snap.investors(code, count=count)

    def roe_history(self, code: str, today: pd.Timestamp | None = None) -> dict[int, float | None]:
        """네이버 금융의 연간 ROE(%). 최근 몇 년만 제공되고 인증키가 필요 없다."""
        from FinanceDataReader.naver import snap

        # 우선주는 회사가 같으므로 보통주로 조회한다
        table = snap.finstate_summary(code[:5] + "0")
        if table is None:
            return {}
        columns = [c for c in table.columns if str(c).replace(" ", "").upper().startswith("ROE")]
        if not columns:
            return {}
        values = pd.to_numeric(table[columns[0]], errors="coerce")
        # 표에는 증권사 추정치도 섞여 있다. 실적이 확정됐을 만큼 지난 결산만 남긴다.
        cutoff = (today or pd.Timestamp.now()) - pd.Timedelta(days=SETTLE_DAYS)
        values = values[values.index.notna() & (values.index + pd.offsets.MonthEnd(0) <= cutoff)]
        roe = {int(d.year): (None if pd.isna(v) else float(v)) for d, v in values.sort_index().items()}
        return roe if any(v is not None for v in roe.values()) else {}

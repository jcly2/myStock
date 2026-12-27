"""스크리너 화면: streamlit run app.py"""
from __future__ import annotations

import duckdb
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from mystock import dart, db, settings
from mystock.indicators import add_indicators
from mystock.screener import Filters, apply, build_table
from mystock.source import FdrSource
from mystock.updater import BackgroundUpdate

UP, DOWN = "#d9363e", "#2f6fde"  # 국내 관례: 상승 빨강, 하락 파랑
MA_COLORS = {5: "#e8a33d", 20: "#3aa76d", 60: "#8a63d2", 120: "#8c8c8c"}

PRESETS: dict[str, dict] = {
    "직접 설정": {},
    "정배열 + 20일선 위": {"aligned": True, "above": True},
    "52주 신고가 5% 이내": {"use_high": True, "high": 5},
    "RSI 과매도 (30 이하)": {"use_rsi": True, "rsi": (0, 30)},
    "거래량 급증 (3배 이상)": {"use_vol": True, "vol": 3.0},
    "저PER·저PBR": {"use_per": True, "per": (0.1, 10.0), "use_pbr": True, "pbr": (0.1, 1.0)},
}
DEFAULTS = {
    "aligned": False, "above": False, "use_high": False, "high": 5, "use_rsi": False,
    "rsi": (0, 30), "use_vol": False, "vol": 2.0, "use_per": False, "per": (0.1, 15.0),
    "use_pbr": False, "pbr": (0.1, 1.5), "use_roe": False, "roe": 10.0,
    "use_1m": False, "r1m": 0.0, "use_3m": False, "r3m": 0.0,
}

st.set_page_config(page_title="myStock", layout="wide")


def db_version() -> float:
    return db.DB_PATH.stat().st_mtime if db.DB_PATH.exists() else 0.0


@st.cache_data(show_spinner="지표를 계산하는 중입니다...", max_entries=2)
def load_table(version: float) -> pd.DataFrame:
    with db.connect(read_only=True) as con:
        return build_table(con)


@st.cache_data(max_entries=50)
def load_prices(code: str, version: float) -> pd.DataFrame:
    with db.connect(read_only=True) as con:
        return con.execute("SELECT * FROM prices WHERE code = ? ORDER BY date", [code]).df()


@st.cache_data(ttl=600, show_spinner="수급을 불러오는 중입니다...")
def load_investors(code: str) -> pd.DataFrame:
    return FdrSource().investors(code)


@st.cache_resource
def updater() -> BackgroundUpdate:
    """모든 탭이 같은 갱신 작업을 공유한다."""
    return BackgroundUpdate()


SCOPES = {"시가총액 상위 200종목": 200, "시가총액 상위 1,000종목": 1000, "전 종목": None}


def update_controls() -> None:
    job = updater()
    # 이 화면이 알고 있는 상태. 작업이 끝나면 전체를 다시 그려 새 데이터를 읽는다.
    @st.fragment(run_every=1.0 if job.running else None)
    def progress() -> None:
        if not job.running:
            st.rerun()
        if job.total:
            st.progress(min(job.done / job.total, 1.0), f"일봉 받는 중 {job.done:,} / {job.total:,}종목")
        else:
            st.progress(0.0, "전 종목 시세를 확인하는 중")
        if st.button("중단", disabled=job.cancelled):
            job.cancel()

    if job.running:
        progress()
        return
    scope = st.selectbox("받을 범위", list(SCOPES), key="scope",
                         help="처음에는 종목마다 내려받습니다. 전 종목은 15분 이상 걸립니다.")
    if st.button("데이터 업데이트", type="primary"):
        job.start(top=SCOPES[scope])
        st.rerun()
    if job.error:
        st.error(f"업데이트하지 못했습니다. {job.error}")
    elif job.result:
        r = job.result
        st.success(f"{r.date:%Y-%m-%d} 기준으로 {r.downloaded + r.appended:,}종목을 갱신했습니다.")
        for w in r.warnings:
            st.warning(w)
        if r.failed:
            st.warning(f"{len(r.failed):,}종목은 받지 못했습니다. 다시 누르면 재시도합니다.")


@st.cache_data(ttl=86400, show_spinner="사업보고서에서 ROE를 계산하는 중입니다...")
def load_dart_roe(code: str, _key: str) -> dict[int, float | None]:
    return dart.roe_history(code, _key)


@st.cache_data(ttl=86400, show_spinner="네이버에서 ROE를 불러오는 중입니다...")
def load_naver_roe(code: str) -> dict[int, float | None]:
    return FdrSource().roe_history(code)


def dart_key_form(saved: bool) -> None:
    with st.expander("OpenDART 인증키 바꾸기" if saved else "OpenDART 인증키 입력", expanded=not saved):
        st.caption("[OpenDART](https://opendart.fss.or.kr)에서 무료로 발급받을 수 있고, 키는 이 PC에만 저장됩니다. "
                   "키가 없으면 위에서 네이버를 고르세요.")
        with st.form("dart_key", border=False, clear_on_submit=True):
            key = st.text_input("인증키 (40자리)", type="password")
            if st.form_submit_button("저장"):
                try:
                    dart.save_key(key)
                except dart.DartError as e:
                    st.error(str(e))
                else:
                    st.rerun()


def roe_chart(roe: dict[int, float | None]) -> go.Figure:
    years = [str(y) for y in roe]
    values = list(roe.values())
    fig = go.Figure(go.Bar(
        x=years, y=[0 if v is None else v for v in values],
        text=["-" if v is None else f"{v:.1f}%" for v in values],
        textposition="outside", cliponaxis=False,
        marker_color=[DOWN if v is not None and v < 0 else "#3aa76d" for v in values],
        hovertemplate="%{x}년 %{text}<extra></extra>"))
    known = [v for v in values if v is not None] or [0]
    top, bottom = max(max(known), 0), min(min(known), 0)
    pad = max(top - bottom, 1) * 0.2
    fig.update_yaxes(range=[bottom - (pad if bottom < 0 else 0), top + pad], visible=False)
    fig.update_xaxes(type="category")
    fig.update_layout(height=190, margin=dict(l=10, r=10, t=10, b=10))
    return fig


ROE_SOURCES = {"naver": "네이버 (바로 보기, 최근 몇 년)", "dart": "OpenDART (10년, 무료 인증키 필요)"}


def roe_section(code: str) -> None:
    key = dart.load_key()
    if "roe_source" not in st.session_state:
        saved = settings.load().get("roe_source")
        st.session_state.roe_source = saved if saved in ROE_SOURCES else ("dart" if key else "naver")
    source = st.radio("연도별 ROE", list(ROE_SOURCES), format_func=ROE_SOURCES.get, horizontal=True,
                      key="roe_source",
                      on_change=lambda: settings.save(roe_source=st.session_state.roe_source))
    if source == "dart":
        dart_key_form(bool(key))
        if not key:
            return
    try:
        roe = load_dart_roe(code, key) if source == "dart" else load_naver_roe(code)
    except dart.DartError as e:
        st.warning(str(e))
        return
    except Exception as e:
        st.warning(f"ROE를 불러오지 못했습니다: {type(e).__name__}")
        return
    if not roe:
        st.info("네이버에 이 종목의 연간 ROE가 없습니다.")
        return
    st.plotly_chart(roe_chart(roe), key="roe", config={"displayModeBar": False})
    st.caption("사업보고서의 지배주주 순이익 ÷ 평균 자본 (OpenDART). '-'는 자료가 없거나 자본잠식인 해입니다."
               if source == "dart" else
               "네이버 금융의 연간 실적. 증권사 추정치는 뺐습니다. '-'는 자료가 없는 해입니다.")


def apply_preset() -> None:
    st.session_state.update({**DEFAULTS, **PRESETS[st.session_state.preset]})


def optional(label: str, key: str, widget, *args, **kwargs):
    """체크했을 때만 값을 돌려주는 조건."""
    on = st.checkbox(label, key=f"use_{key}")
    if not on:
        return None
    return widget(label, *args, key=kwargs.pop("state"), label_visibility="collapsed", **kwargs)


def sidebar() -> Filters:
    for k, v in DEFAULTS.items():
        st.session_state.setdefault(k, v)
    with st.sidebar:
        st.header("조건")
        st.selectbox("프리셋", list(PRESETS), key="preset", on_change=apply_preset)
        markets = st.multiselect("시장", ["KOSPI", "KOSDAQ"], default=["KOSPI", "KOSDAQ"])
        marcap = st.number_input("최소 시가총액 (억원)", 0, value=1000, step=500)
        amount = st.number_input("최소 거래대금 (억원, 20일 평균)", 0, value=10, step=5)
        st.subheader("추세")
        aligned = st.checkbox("이동평균 정배열 (5>20>60>120)", key="aligned")
        above = st.checkbox("종가가 20일선 위", key="above")
        high = optional("52주 고가 대비 하락률 (% 이내)", "high", st.slider, 0, 50, state="high")
        r1m = optional("1개월 수익률 (% 이상)", "1m", st.number_input, step=5.0, state="r1m")
        r3m = optional("3개월 수익률 (% 이상)", "3m", st.number_input, step=5.0, state="r3m")
        rsi = optional("RSI(14) 범위", "rsi", st.slider, 0, 100, state="rsi")
        vol = optional("거래량 (20일 평균의 배수 이상)", "vol", st.number_input, 0.0, step=0.5, state="vol")
        st.subheader("가치")
        per = optional("PER 범위", "per", st.slider, 0.1, 100.0, step=0.1, state="per")
        pbr = optional("PBR 범위", "pbr", st.slider, 0.1, 20.0, step=0.1, state="pbr")
        roe = optional("ROE (% 이상)", "roe", st.number_input, step=1.0, state="roe")
        st.subheader("제외")
        spac = st.checkbox("스팩", value=True)
        pref = st.checkbox("우선주", value=True)
        caution = st.checkbox("관리·투자주의환기 종목", value=True)
    return Filters(
        markets=tuple(markets), exclude_spac=spac, exclude_preferred=pref, exclude_caution=caution,
        marcap_min=marcap, amount_min=amount, per=per, pbr=pbr, roe_min=roe, rsi=rsi,
        ret_1m_min=r1m, ret_3m_min=r3m, from_high_min=None if high is None else -high,
        volume_ratio_min=vol, aligned=aligned, above_ma20=above,
    )


COLUMNS = {
    "name": st.column_config.TextColumn("종목명", pinned=True),
    "code": st.column_config.TextColumn("코드"),
    "market": st.column_config.TextColumn("시장"),
    "close": st.column_config.NumberColumn("종가", format="localized"),
    "ret_1d": st.column_config.NumberColumn("1일 %", format="%.1f"),
    "ret_1m": st.column_config.NumberColumn("1개월 %", format="%.1f"),
    "ret_3m": st.column_config.NumberColumn("3개월 %", format="%.1f"),
    "ret_1y": st.column_config.NumberColumn("1년 %", format="%.1f"),
    "marcap": st.column_config.NumberColumn("시총 (억)", format="localized"),
    "amount_20d": st.column_config.NumberColumn("거래대금 (억)", format="localized"),
    "per": st.column_config.NumberColumn("PER", format="%.1f"),
    "pbr": st.column_config.NumberColumn("PBR", format="%.2f"),
    "roe": st.column_config.NumberColumn("ROE %", format="%.1f"),
    "rsi14": st.column_config.NumberColumn("RSI", format="%.0f"),
    "from_high": st.column_config.NumberColumn("52주 고가 대비 %", format="%.1f"),
    "volume_ratio": st.column_config.NumberColumn("거래량 배수", format="%.1f"),
}


def won(eok: float) -> str:
    """억원 단위 숫자를 읽기 쉽게 표시한다."""
    return f"{eok / 10000:,.1f}조" if eok >= 10000 else f"{eok:,.0f}억"


def price_chart(prices: pd.DataFrame, days: int) -> go.Figure:
    df = add_indicators(prices).tail(days)
    x = df["date"].dt.strftime("%Y-%m-%d")  # 문자열 축으로 휴장일 공백을 없앤다
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.03,
                        row_heights=[0.62, 0.19, 0.19])
    fig.add_trace(go.Candlestick(
        x=x, open=df["open"], high=df["high"], low=df["low"], close=df["close"], name="주가",
        increasing=dict(line_color=UP, fillcolor=UP), decreasing=dict(line_color=DOWN, fillcolor=DOWN),
        showlegend=False), row=1, col=1)
    for n, color in MA_COLORS.items():
        fig.add_trace(go.Scatter(x=x, y=df[f"ma{n}"], name=f"{n}일선",
                                 line=dict(color=color, width=1.4)), row=1, col=1)
    colors = [UP if c >= o else DOWN for o, c in zip(df["open"], df["close"])]
    fig.add_trace(go.Bar(x=x, y=df["volume"], marker_color=colors, name="거래량",
                         showlegend=False), row=2, col=1)
    fig.add_trace(go.Scatter(x=x, y=df["rsi14"], line=dict(color="#8a63d2", width=1.4), name="RSI",
                             showlegend=False), row=3, col=1)
    for level in (30, 70):
        fig.add_hline(y=level, line_dash="dot", line_color="#999", line_width=1, row=3, col=1)
    fig.update_xaxes(type="category", nticks=8, rangeslider_visible=False)
    fig.update_yaxes(title_text="주가", tickformat=",", row=1, col=1)
    fig.update_yaxes(title_text="거래량", row=2, col=1)
    fig.update_yaxes(title_text="RSI", range=[0, 100], row=3, col=1)
    fig.update_layout(height=640, margin=dict(l=10, r=10, t=30, b=10), hovermode="x unified",
                      legend=dict(orientation="h", y=1.06))
    return fig


def detail(row: pd.Series, version: float) -> None:
    st.subheader(f"{row['name']} ({row['code']})")
    cols = st.columns(6)
    cols[0].metric("종가 (원)", f"{row['close']:,.0f}", f"{row['ret_1d']:+.1f}%", delta_color="inverse")
    cols[1].metric("시가총액", "-" if pd.isna(row["marcap"]) else won(row["marcap"]))
    for col, label, value, fmt in (
        (cols[2], "PER", row["per"], "{:.1f}"),
        (cols[3], "PBR", row["pbr"], "{:.2f}"),
        (cols[4], "ROE", row["roe"], "{:.1f}%"),
        (cols[5], "외국인 비율", row["foreign_ratio"], "{:.1f}%"),
    ):
        col.metric(label, "-" if pd.isna(value) else fmt.format(value))
    span = st.radio("기간", ["3개월", "6개월", "1년", "3년"], index=2, horizontal=True)
    days = {"3개월": 60, "6개월": 120, "1년": 250, "3년": 750}[span]
    roe_area = st.container()  # 자리는 기간 바로 아래, 조회는 차트를 그린 뒤에 한다
    st.plotly_chart(price_chart(load_prices(row["code"], version), days), key="chart")
    with roe_area:
        roe_section(row["code"])
    if st.toggle("기관·외국인 순매매 보기 (네이버에서 조회)"):
        try:
            inv = load_investors(row["code"])
        except Exception as e:
            st.warning(f"수급 데이터를 불러오지 못했습니다: {type(e).__name__}")
        else:
            total = inv[["기관순매매량", "외국인순매매량"]].astype(float).cumsum()
            fig = go.Figure([go.Scatter(x=total.index, y=total[c], name=c.replace("순매매량", ""),
                                        line=dict(color=k, width=2))
                             for c, k in (("기관순매매량", "#3aa76d"), ("외국인순매매량", "#e8a33d"))])
            fig.update_layout(height=300, margin=dict(l=10, r=10, t=30, b=10), hovermode="x unified",
                              yaxis=dict(title="누적 순매매 (주)", tickformat=","))
            st.plotly_chart(fig, key="investors")


def main() -> None:
    st.title("국내주식 스크리너")
    if not db.DB_PATH.exists():
        st.info("아직 데이터가 없습니다. 받을 범위를 고르고 '데이터 업데이트'를 누르세요.")
        update_controls()
        return
    version = db_version()
    try:
        table = load_table(version)
    except duckdb.IOException:
        st.warning("DB를 열 수 없습니다. 잠시 후 새로고침하세요.")
        return
    if table.empty:
        st.info("일봉이 비어 있습니다. 데이터를 다시 받으세요.")
        update_controls()
        return
    with st.sidebar:
        st.header("데이터")
        update_controls()
    filters = sidebar()
    result = apply(table, filters)
    st.caption(f"기준일 {table['date'].max():%Y-%m-%d} · 전체 {len(table):,}종목 중 {len(result):,}종목 · "
               "PER·PBR·ROE는 수집 시점의 값 · 조건 검색 결과이며 매수 추천이 아닙니다")
    if result.empty:
        st.info("조건에 맞는 종목이 없습니다. 조건을 완화해 보세요.")
        return
    event = st.dataframe(result.round({"marcap": 0, "amount_20d": 0}), column_order=list(COLUMNS), column_config=COLUMNS, hide_index=True,
                         height=380, on_select="rerun", selection_mode="single-row", key="table")
    st.download_button("CSV 저장", result.to_csv(index=False).encode("utf-8-sig"),
                       f"screener_{table['date'].max():%Y%m%d}.csv", "text/csv")
    rows = [i for i in event.selection.rows if i < len(result)]
    if not rows:
        st.caption("표 왼쪽 칸을 눌러 종목을 고르면 차트가 바뀝니다. 지금은 첫 번째 종목입니다.")
    detail(result.iloc[rows[0] if rows else 0], version)


main()

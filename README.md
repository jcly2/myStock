# myStock

국내주식(코스피·코스닥) 일봉을 모아 조건에 맞는 종목을 찾는 프로그램입니다.
FinanceDataReader를 쓰므로 증권사 계좌가 필요 없습니다. 10년치 ROE를 볼 때만 무료 OpenDART 키가 필요합니다.

## 시작하기

[uv](https://docs.astral.sh/uv/)가 있다면 이 폴더에서 실행합니다.

```powershell
uv sync
uv run python -m mystock sync --top 200   # 시가총액 상위 200종목으로 시험
uv run streamlit run app.py               # 개발용: 브라우저로 열기
uv run python launch.py                   # 전용 창으로 열기
```

uv 없이 pip로 설치할 때 (Python 3.11 이상):

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install finance-datareader duckdb pandas plotly streamlit tqdm
python -m mystock sync --top 200
streamlit run app.py
```

## 설치 파일 배포

`dist/myStock-Setup.exe` 하나만 전달하면 됩니다. 64비트 Windows용이고, 받는 사람은 Python이나 관리자 권한이 필요 없습니다.

1. 설치 후 바탕화면의 myStock을 실행하면 전용 창이 열립니다.
2. '데이터 업데이트'를 눌러 데이터를 받습니다.
3. 창을 닫으면 프로그램도 끝납니다.

- 데이터와 로그: `%LOCALAPPDATA%\myStock` (오류가 나면 `mystock.log`와 `window.log` 확인)
- 화면 표시에 Microsoft Edge WebView2 런타임을 씁니다. Windows 11에는 기본으로 있고, 없으면 실행할 때 다운로드 페이지를 안내합니다.
- 코드 서명이 없어 처음 실행할 때 Windows SmartScreen 경고가 나올 수 있습니다.
- 코드를 고친 뒤 다시 만들기: Ubuntu 또는 WSL에서 `bash packaging/build.sh`

## 명령

| 명령 | 하는 일 |
|---|---|
| `python -m mystock sync` | 전 종목 일봉 갱신. 처음에는 종목마다 내려받아 오래 걸립니다 |
| `python -m mystock sync --top 200` | 시가총액 상위 종목만 갱신 |
| `python -m mystock status` | 저장된 데이터 요약 |
| `uv run pytest` | 테스트 |

- 도중에 멈춰도 다시 실행하면 이어서 받습니다.
- **거래일마다 장 마감 후 저녁에 한 번** 실행하세요. 하루치만 비어 있으면 전 종목 시세 한 번으로 끝나 빠릅니다. 며칠을 거르면 종목별로 다시 받습니다.
- `--top`으로 받은 종목만 화면에 나옵니다.

## 구조

| 파일 | 역할 |
|---|---|
| `mystock/source.py` | 외부 데이터. 증권사 API로 바꿀 때 여기만 교체 |
| `mystock/collector.py` | 수집과 갱신, 액면분할 감지 |
| `mystock/db.py` | DuckDB 테이블 |
| `mystock/indicators.py` | 이동평균, RSI, 수익률 |
| `mystock/screener.py` | 조건 필터. 새 조건은 여기에 추가 |
| `mystock/dart.py` | OpenDART 사업보고서로 연도별 ROE 계산 |
| `mystock/settings.py` | 화면에서 고른 설정 저장 |
| `mystock/updater.py` | 화면을 막지 않는 갱신 작업 |
| `app.py` | Streamlit 화면 |
| `launch.py` | 설치판 실행기. 화면 서버를 켜고 전용 창에 표시 |
| `packaging/` | 설치 파일 빌드 |

데이터는 `data/mystock.duckdb`에 저장됩니다.

## 연도별 ROE

종목 화면의 기간 아래에서 자료를 고릅니다. 고른 값은 다음 실행에도 유지됩니다.

| 자료 | 기간 | 준비 |
|---|---|---|
| 네이버 (기본값) | 최근 몇 년 | 없음 |
| OpenDART | 10년 | [OpenDART](https://opendart.fss.or.kr) 무료 인증키 |

- 네이버 값에서는 증권사 추정치를 빼고, 결산 후 90일이 지난 해만 보여 줍니다.
- OpenDART 값은 지배주주 순이익 ÷ 지배주주 자본의 기초·기말 평균입니다. 연결재무제표가 없으면 별도 기준으로 계산합니다.
- 인증키는 데이터 폴더의 `dart_key.txt`에 저장되고 Git과 설치 파일에는 들어가지 않습니다.

## 알아둘 점

- 네이버 일봉은 최근 3,000거래일까지만 제공되며, 비공식 경로라 예고 없이 바뀔 수 있습니다.
- PER·PBR·ROE는 수집한 날의 값입니다. 과거 날짜의 백테스트에 쓰면 미래 정보가 섞입니다.
- 상장폐지 종목의 시세가 없어, 이 데이터만으로 백테스트하면 수익률이 실제보다 좋게 나옵니다.
- `snapshots` 테이블에는 실행한 날의 전 종목 목록이 쌓입니다. 나중에 위 문제를 줄이는 데 쓸 수 있습니다.
- 거래대금(20일 평균)은 종가 × 거래량으로 계산한 근사치입니다.
- 스크리너 결과는 조건에 맞는 종목 목록일 뿐 매수 추천이 아닙니다.

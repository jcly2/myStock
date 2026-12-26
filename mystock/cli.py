"""명령줄 도구: python -m mystock sync | status"""
from __future__ import annotations

import argparse
import sys

import duckdb
from tqdm import tqdm

from mystock import db
from mystock.updater import update


def cmd_sync(args) -> int:
    print("전 종목 시세를 확인하는 중입니다...")
    r = update(top=args.top, delay=args.delay,
               progress=lambda codes: tqdm(codes, desc="일봉 수집", unit="종목"))
    print(f"\n기준일 {r.date:%Y-%m-%d}")
    print(f"  전체 다운로드 {r.downloaded:,} / 하루치 추가 {r.appended:,} / 이미 최신 {r.up_to_date:,}")
    for w in r.warnings:
        print(f"  주의: {w}")
    if r.failed:
        print(f"  실패 {len(r.failed):,}종목 (다시 실행하면 재시도합니다)")
        for code, why in list(r.failed.items())[:5]:
            print(f"    {code}: {why[:120]}")
    return 0 if r.downloaded or r.appended or r.up_to_date else 1


def cmd_status(_args) -> int:
    if not db.DB_PATH.exists():
        print("아직 데이터가 없습니다. 먼저 sync를 실행하세요.")
        return 1
    with db.connect(read_only=True) as con:
        codes, rows, first, last = con.execute(
            "SELECT count(DISTINCT code), count(*), min(date), max(date) FROM prices"
        ).fetchone()
        days = con.execute("SELECT count(DISTINCT date) FROM snapshots").fetchone()[0]
    print(f"종목 {codes:,}개, 일봉 {rows:,}건, 기간 {first} ~ {last}")
    print(f"전 종목 시세 보관 일수: {days}일")
    print(f"DB 파일: {db.DB_PATH}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mystock", description="국내주식 데이터 수집기")
    sub = p.add_subparsers(required=True)
    s = sub.add_parser("sync", help="일봉과 종목 정보를 갱신")
    s.add_argument("--top", type=int, help="시가총액 상위 N종목만 (예: 200)")
    s.add_argument("--delay", type=float, default=0.3, help="요청 간격(초), 기본 0.3")
    s.set_defaults(func=cmd_sync)
    sub.add_parser("status", help="저장된 데이터 요약").set_defaults(func=cmd_status)
    args = p.parse_args(argv)
    try:
        return args.func(args)
    except duckdb.IOException as e:
        print(f"DB를 열 수 없습니다. 다른 수집 작업이나 화면이 사용 중인지 확인하세요.\n  {e}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\n중단했습니다. 다시 실행하면 이어서 받습니다.", file=sys.stderr)
    except Exception as e:
        print(f"수집 실패: {type(e).__name__}: {e}", file=sys.stderr)
    return 1

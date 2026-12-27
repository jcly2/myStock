"""DB 갱신. 작업용 사본에 쓴 뒤 교체하므로 갱신 중에도 화면을 볼 수 있다."""
from __future__ import annotations

import os
import shutil
import threading
import time
import traceback
from pathlib import Path

from mystock import db
from mystock.collector import SyncResult, sync
from mystock.source import FdrSource, MarketSource


def publish(work: Path, target: Path, attempts: int = 100) -> None:
    """Windows에서는 화면이 파일을 읽는 순간 교체가 거부되므로 잠시 재시도한다."""
    for i in range(attempts):
        try:
            os.replace(work, target)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.1)


def update(source: MarketSource | None = None, path: Path | None = None, **options) -> SyncResult:
    target = Path(path or db.DB_PATH)
    work = target.with_suffix(".work.duckdb")
    target.parent.mkdir(parents=True, exist_ok=True)
    # 이전 작업이 강제 종료됐다면 남은 사본에서 이어서 받는다.
    if not work.exists() and target.exists():
        partial = target.with_suffix(".copying")
        shutil.copyfile(target, partial)
        os.replace(partial, work)
    collected = False
    try:
        with db.connect(work) as con:
            try:
                return sync(con, source or FdrSource(), **options)
            finally:
                collected = con.execute("SELECT count(*) FROM prices").fetchone()[0] > 0
    finally:
        if collected:  # 중단되거나 일부 실패해도 받은 만큼은 반영한다
            publish(work, target)


class BackgroundUpdate:
    """화면에서 실행하는 갱신 작업. 동시에 하나만 돈다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self.running = False
        self.done = 0
        self.total = 0
        self.result: SyncResult | None = None
        self.error: str | None = None

    def start(self, **options) -> bool:
        with self._lock:
            if self.running:
                return False
            self.running = True
        self.done = self.total = 0
        self.result = self.error = None
        self._cancel.clear()
        self._flag = db.DB_PATH.parent / "updating"
        self._flag.parent.mkdir(parents=True, exist_ok=True)
        self._flag.touch()  # 전용 창이 닫기 전에 확인하는 표시
        threading.Thread(target=self._run, kwargs=options, daemon=True).start()
        return True

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def _track(self, codes: list[str]):
        self.total = len(codes)
        for code in codes:
            if self._cancel.is_set():
                return
            yield code
            self.done += 1

    def _run(self, **options) -> None:
        try:
            self.result = update(progress=self._track, **options)
        except Exception as e:
            traceback.print_exc()  # 설치판에서는 mystock.log에 남는다
            self.error = str(e) or type(e).__name__
        finally:
            self._flag.unlink(missing_ok=True)
            self.running = False

"""화면에서 고른 설정. 데이터 폴더의 settings.json에 둔다."""
from __future__ import annotations

import json

from mystock import db


def _path():
    return db.DB_PATH.parent / "settings.json"


def load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(**changes) -> None:
    try:
        _path().write_text(json.dumps({**load(), **changes}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass  # 저장하지 못해도 이번 실행에서는 고른 대로 동작한다

"""과거 일봉 다운로드 (네이버 금융 차트 데이터, 액면분할 등이 반영된 수정주가)."""
from __future__ import annotations

import csv
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from .broker.base import Bar

URL = "https://fchart.stock.naver.com/sise.nhn"


def parse_naver_xml(raw: bytes) -> tuple[str, list[Bar]]:
    text = raw.decode("euc-kr", errors="replace")
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)  # EUC-KR 선언은 파서가 지원 안 함
    root = ET.fromstring(text)
    chart = root.find("chartdata")
    if chart is None:
        raise ValueError("응답에 chartdata가 없습니다 (종목코드 확인)")
    bars = []
    for item in chart.findall("item"):
        d, o, h, l, c, *_ = item.get("data", "").split("|")
        if not (d.isdigit() and len(d) == 8):
            continue
        bars.append(Bar(f"{d[:4]}-{d[4:6]}-{d[6:]}", float(o), float(h), float(l), float(c)))
    return chart.get("name", ""), bars


def fetch_daily(symbol: str, days: int = 750) -> tuple[str, list[Bar]]:
    if not (symbol.isdigit() and len(symbol) == 6):
        raise ValueError("종목코드는 6자리 숫자입니다 (예: 005930)")
    q = urllib.parse.urlencode({"symbol": symbol, "timeframe": "day", "count": days,
                                "requestType": 0})
    req = urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return parse_naver_xml(resp.read())


def save_bars(bars: list[Bar], path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "open", "high", "low", "close"])
        for b in bars:
            w.writerow([b.date, b.open, b.high, b.low, b.close])

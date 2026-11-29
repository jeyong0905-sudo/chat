"""금액·비율 표시: 이익은 +, 손실은 - 부호를 항상 붙인다."""
from __future__ import annotations


def signed_won(v: float) -> str:
    v = round(v)
    return f"{v:+,}원" if v else "0원"


def signed_pct(v: float) -> str:
    return f"{v:+.2%}" if round(v, 4) else "0.00%"


def pnl_text(pnl: float, pct: float | None = None) -> str:
    """예: '+12,340원 (+3.21%) 이익' / '-5,000원 (-1.20%) 손실'."""
    word = "이익" if round(pnl) > 0 else "손실" if round(pnl) < 0 else "본전"
    body = signed_won(pnl) + (f" ({signed_pct(pct)})" if pct is not None else "")
    return f"{body} {word}"

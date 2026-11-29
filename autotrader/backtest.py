"""일봉 CSV 또는 합성 데이터로 전략 백테스트.

CSV 컬럼: date, close (필수) / open, high, low (선택; 변동성 돌파는 필요)
"""
from __future__ import annotations

import csv
import random
from dataclasses import dataclass

from .broker.base import Bar, Position
from .config import Config
from .risk import RiskManager
from .strategy import Signal, make_strategy

from .risk import FEE_RATE as FEE, TAX_RATE as TAX


@dataclass
class BacktestResult:
    strategy: str
    start_cash: float
    end_value: float
    trades: int
    wins: int
    max_drawdown: float
    buy_hold_return: float
    invested: float = 0.0  # 한 번에 투입되는 최대 금액 (종목당 한도)

    @property
    def total_return(self) -> float:
        return self.end_value / self.start_cash - 1

    @property
    def return_on_invested(self) -> float:
        """종목당 한도만큼만 투자하므로, 단순보유와 비교하려면 투입금 대비 수익률을 본다."""
        return (self.end_value - self.start_cash) / self.invested if self.invested else 0.0

    def summary(self) -> str:
        win_rate = self.wins / self.trades if self.trades else 0
        return (f"[{self.strategy:9}] 투입금 대비 {self.return_on_invested:+8.2%} "
                f"(단순보유 {self.buy_hold_return:+8.2%}) | 전체 계좌 {self.total_return:+6.2%} | "
                f"매도 {self.trades:3}회, 승률 {win_rate:3.0%} | 최대낙폭 {self.max_drawdown:.2%}")


def _num(v: str) -> float:
    return float(v.replace(",", ""))


def load_bars(path: str) -> list[Bar]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("빈 CSV")
    keys = {k.lower().strip(): k for k in rows[0]}

    def col(*names):
        return next((keys[n] for n in names if n in keys), None)

    c = col("close", "종가", "stck_clpr")
    if not c:
        raise ValueError("close(종가) 컬럼이 필요합니다")
    o, h, l, d = col("open", "시가"), col("high", "고가"), col("low", "저가"), col("date", "날짜")
    bars = []
    for i, r in enumerate(rows):
        close = _num(r[c])
        bars.append(Bar(r[d] if d else str(i),
                        _num(r[o]) if o else close, _num(r[h]) if h else close,
                        _num(r[l]) if l else close, close))
    if len(bars) > 1 and bars[0].date > bars[-1].date:  # 최신순 CSV면 뒤집기
        bars.reverse()
    return bars


def load_closes(path: str) -> list[float]:
    return [b.close for b in load_bars(path)]


def synthetic_bars(n: int = 500, seed: int = 42) -> list[Bar]:
    rng = random.Random(seed)
    p, out = 50_000.0, []
    for i in range(n):
        o = p * (1 + rng.gauss(0, 0.005))
        c = o * (1 + rng.gauss(0.0003, 0.02))
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.008)))
        lo = min(o, c) * (1 - abs(rng.gauss(0, 0.008)))
        out.append(Bar(str(i), round(o), round(h), round(lo), round(c)))
        p = c
    return out


def synthetic_closes(n: int = 500, seed: int = 42) -> list[float]:
    return [b.close for b in synthetic_bars(n, seed)]


def backtest(data: list[Bar] | list[float], cfg: Config, cash: float = 10_000_000,
             start: int = 0) -> BacktestResult:
    """start: 이 인덱스부터 매매 (그 전 데이터는 지표 계산용으로만 사용)."""
    bars = [b if isinstance(b, Bar) else Bar(str(i), b, b, b, b) for i, b in enumerate(data)]
    strat = make_strategy(cfg.strategy)
    risk = RiskManager(cfg.risk)
    start_cash = cash
    pos: Position | None = None
    trades = wins = 0
    peak, mdd = cash, 0.0
    first = max(strat.lookback, start)

    def sell(price: float) -> None:
        nonlocal cash, pos, trades, wins
        cash += price * pos.qty * (1 - FEE - TAX)
        trades += 1
        wins += price * (1 - FEE - TAX) > pos.avg_price * (1 + FEE)
        pos = None

    for i in range(first, len(bars)):
        bar, window = bars[i], bars[: i + 1]

        if strat.exit_at_close:
            # 변동성 돌파: 장중 목표가 도달 시 목표가(또는 갭상승 시 시가)에 매수 → 종가 매도
            target = strat.target(window)
            if target and bar.high >= target:
                fill = max(target, bar.open)
                qty = risk.buy_qty(fill, cash)
                if qty:
                    cash -= fill * qty * (1 + FEE)
                    pos = Position("BT", qty, fill)
                    stop = fill * (1 - cfg.risk.stop_loss_pct)
                    sell(stop if bar.low <= stop else bar.close)  # 보수적으로 손절 먼저 가정
        else:
            price = bar.close
            reason = None
            if pos:
                reason = risk.exit_reason(pos, price)
                if not reason and strat.signal(window) is Signal.SELL:
                    reason = "signal"
            if pos and reason:
                sell(price)
            elif not pos and strat.signal(window) is Signal.BUY:
                qty = risk.buy_qty(price, cash)
                if qty:
                    cash -= price * qty * (1 + FEE)
                    pos = Position("BT", qty, price)

        value = cash + (pos.qty * bar.close if pos else 0)
        peak = max(peak, value)
        mdd = max(mdd, 1 - value / peak)

    end_value = cash + (pos.qty * bars[-1].close if pos else 0)
    bh = bars[-1].close / bars[first].close - 1 if len(bars) > first else 0.0
    return BacktestResult(strat.name, start_cash, end_value, trades, wins, mdd, bh,
                          invested=min(cfg.risk.max_position_krw, start_cash))

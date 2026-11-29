"""일봉 CSV(date,close) 또는 합성 데이터로 전략 백테스트."""
from __future__ import annotations

import csv
import random
from dataclasses import dataclass

from .broker.base import Position
from .config import Config
from .risk import RiskManager
from .strategy import MACrossStrategy, Signal

FEE, TAX = 0.00015, 0.0018


@dataclass
class BacktestResult:
    start_cash: float
    end_value: float
    trades: int
    wins: int
    max_drawdown: float
    buy_hold_return: float

    @property
    def total_return(self) -> float:
        return self.end_value / self.start_cash - 1

    def summary(self) -> str:
        win_rate = self.wins / self.trades if self.trades else 0
        return (f"최종 평가액 {self.end_value:,.0f}원 | 수익률 {self.total_return:+.2%} "
                f"(단순보유 {self.buy_hold_return:+.2%}) | 매도 {self.trades}회, "
                f"승률 {win_rate:.0%} | 최대낙폭 {self.max_drawdown:.2%}")


def load_closes(path: str) -> list[float]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    key = next(k for k in rows[0] if k.lower() in ("close", "종가", "stck_clpr"))
    return [float(r[key].replace(",", "")) for r in rows]


def synthetic_closes(n: int = 500, seed: int = 42) -> list[float]:
    rng = random.Random(seed)
    p, out = 50_000.0, []
    for _ in range(n):
        p *= 1 + rng.gauss(0.0003, 0.02)
        out.append(round(p))
    return out


def backtest(closes: list[float], cfg: Config, cash: float = 10_000_000) -> BacktestResult:
    strat = MACrossStrategy(cfg.strategy)
    risk = RiskManager(cfg.risk)
    start = cash
    pos: Position | None = None
    trades = wins = 0
    peak, mdd = cash, 0.0

    for i in range(strat.lookback, len(closes)):
        price = closes[i]
        window = closes[: i + 1]
        sell_reason = None
        if pos:
            sell_reason = risk.exit_reason(pos, price)
            if not sell_reason and strat.signal(window) is Signal.SELL:
                sell_reason = "dead"
        if pos and sell_reason:
            cash += price * pos.qty * (1 - FEE - TAX)
            trades += 1
            wins += price * (1 - FEE - TAX) > pos.avg_price * (1 + FEE)
            pos = None
        elif not pos and strat.signal(window) is Signal.BUY:
            qty = risk.buy_qty(price, cash)
            if qty:
                cash -= price * qty * (1 + FEE)
                pos = Position("BT", qty, price)

        value = cash + (pos.qty * price if pos else 0)
        peak = max(peak, value)
        mdd = max(mdd, 1 - value / peak)

    end_value = cash + (pos.qty * closes[-1] if pos else 0)
    bh = closes[-1] / closes[strat.lookback] - 1
    return BacktestResult(start, end_value, trades, wins, mdd, bh)

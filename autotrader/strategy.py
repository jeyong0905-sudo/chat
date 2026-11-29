"""매매 신호: 이동평균 골든/데드 크로스 + RSI 과매수 필터."""
from __future__ import annotations

from enum import Enum

from .config import StrategyConfig


class Signal(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


def sma(values: list[float], n: int) -> float:
    return sum(values[-n:]) / n


def rsi(values: list[float], period: int = 14) -> float:
    if len(values) <= period:
        return 50.0
    gains = losses = 0.0
    for a, b in zip(values[-period - 1:-1], values[-period:]):
        d = b - a
        if d > 0:
            gains += d
        else:
            losses -= d
    if losses == 0:
        return 100.0
    rs = gains / losses
    return 100 - 100 / (1 + rs)


class MACrossStrategy:
    def __init__(self, cfg: StrategyConfig):
        self.cfg = cfg

    @property
    def lookback(self) -> int:
        return max(self.cfg.long_window, self.cfg.rsi_period) + 1

    def signal(self, closes: list[float]) -> Signal:
        s, l = self.cfg.short_window, self.cfg.long_window
        if len(closes) < l + 1:
            return Signal.HOLD
        prev, cur = closes[:-1], closes
        prev_diff = sma(prev, s) - sma(prev, l)
        cur_diff = sma(cur, s) - sma(cur, l)
        if prev_diff <= 0 < cur_diff:
            if rsi(closes, self.cfg.rsi_period) >= self.cfg.rsi_overbought:
                return Signal.HOLD
            return Signal.BUY
        if prev_diff >= 0 > cur_diff:
            return Signal.SELL
        return Signal.HOLD

"""매매 전략.

- ma_cross  : 이동평균 골든/데드 크로스 + RSI 과매수 필터
- bollinger : 볼린저밴드 하단 이탈 후 복귀 시 매수, 상단 도달 시 매도
- breakout  : 변동성 돌파(오늘 시가 + k × 전일 변동폭 돌파 시 매수, 장 마감 전 전량 매도)

새 전략은 Strategy를 상속해 signal(bars)를 구현하고 STRATEGIES에 등록하면 된다.
bars의 마지막 봉은 '오늘'(장중이면 close=현재가)이다.
"""
from __future__ import annotations

import math
from enum import Enum

from .broker.base import Bar
from .config import StrategyConfig


class Signal(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


def sma(values: list[float], n: int) -> float:
    return sum(values[-n:]) / n


def stdev(values: list[float], n: int) -> float:
    w = values[-n:]
    m = sum(w) / n
    return math.sqrt(sum((x - m) ** 2 for x in w) / n)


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
    return 100 - 100 / (1 + gains / losses)


class Strategy:
    name = "base"
    exit_at_close = False  # True면 엔진이 장 마감 직전(또는 다음 날) 보유분을 정리

    def __init__(self, cfg: StrategyConfig):
        self.cfg = cfg

    @property
    def lookback(self) -> int:
        raise NotImplementedError

    def signal(self, bars: list[Bar]) -> Signal:
        raise NotImplementedError

    def describe(self, bars: list[Bar]) -> str:
        """대시보드에 보여줄 지표 요약."""
        return ""


class MACrossStrategy(Strategy):
    name = "ma_cross"

    @property
    def lookback(self) -> int:
        return max(self.cfg.long_window, self.cfg.rsi_period) + 1

    def signal(self, bars: list[Bar]) -> Signal:
        closes = [b.close for b in bars]
        s, l = self.cfg.short_window, self.cfg.long_window
        if len(closes) < l + 1:
            return Signal.HOLD
        prev_diff = sma(closes[:-1], s) - sma(closes[:-1], l)
        cur_diff = sma(closes, s) - sma(closes, l)
        if prev_diff <= 0 < cur_diff:
            if rsi(closes, self.cfg.rsi_period) >= self.cfg.rsi_overbought:
                return Signal.HOLD
            return Signal.BUY
        if prev_diff >= 0 > cur_diff:
            return Signal.SELL
        return Signal.HOLD

    def describe(self, bars: list[Bar]) -> str:
        closes = [b.close for b in bars]
        if len(closes) < self.cfg.long_window:
            return "데이터 부족"
        return (f"MA{self.cfg.short_window} {sma(closes, self.cfg.short_window):,.0f} / "
                f"MA{self.cfg.long_window} {sma(closes, self.cfg.long_window):,.0f} / "
                f"RSI {rsi(closes, self.cfg.rsi_period):.0f}")


class BollingerStrategy(Strategy):
    name = "bollinger"

    @property
    def lookback(self) -> int:
        return self.cfg.bb_period + 1

    def bands(self, closes: list[float]) -> tuple[float, float, float]:
        n, k = self.cfg.bb_period, self.cfg.bb_k
        mid = sma(closes, n)
        sd = stdev(closes, n)
        return mid - k * sd, mid, mid + k * sd

    def signal(self, bars: list[Bar]) -> Signal:
        closes = [b.close for b in bars]
        if len(closes) < self.cfg.bb_period + 1:
            return Signal.HOLD
        prev_lo, _, _ = self.bands(closes[:-1])
        lo, _, up = self.bands(closes)
        if closes[-2] < prev_lo and closes[-1] >= lo:
            return Signal.BUY
        if closes[-1] >= up:
            return Signal.SELL
        return Signal.HOLD

    def describe(self, bars: list[Bar]) -> str:
        closes = [b.close for b in bars]
        if len(closes) < self.cfg.bb_period:
            return "데이터 부족"
        lo, mid, up = self.bands(closes)
        return f"하단 {lo:,.0f} / 중심 {mid:,.0f} / 상단 {up:,.0f}"


class BreakoutStrategy(Strategy):
    name = "breakout"
    exit_at_close = True

    @property
    def lookback(self) -> int:
        return 2

    def target(self, bars: list[Bar]) -> float | None:
        if len(bars) < 2:
            return None
        y, today = bars[-2], bars[-1]
        return today.open + self.cfg.breakout_k * (y.high - y.low)

    def signal(self, bars: list[Bar]) -> Signal:
        t = self.target(bars)
        if t is not None and bars[-1].close >= t:
            return Signal.BUY
        return Signal.HOLD

    def describe(self, bars: list[Bar]) -> str:
        t = self.target(bars)
        return f"돌파 목표가 {t:,.0f}" if t else "데이터 부족"


STRATEGIES: dict[str, type[Strategy]] = {
    c.name: c for c in (MACrossStrategy, BollingerStrategy, BreakoutStrategy)
}


def make_strategy(cfg: StrategyConfig) -> Strategy:
    try:
        return STRATEGIES[cfg.name](cfg)
    except KeyError:
        raise ValueError(f"알 수 없는 전략: {cfg.name} (가능: {', '.join(STRATEGIES)})") from None

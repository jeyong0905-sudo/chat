"""API 키 없이 돌려볼 수 있는 가상 브로커 (랜덤워크 일봉, tick 한 번 = 하루)."""
from __future__ import annotations

import datetime as dt
import random

from .base import Bar, Broker, OrderResult, Position


class SimBroker(Broker):
    def __init__(self, cash: float = 10_000_000, seed: int | None = None,
                 fee_rate: float = 0.00015, tax_rate: float = 0.0018):
        self.cash = cash
        self.fee_rate = fee_rate
        self.tax_rate = tax_rate  # 매도 시 거래세
        self.rng = random.Random(seed)
        self.positions: dict[str, Position] = {}
        self._bars: dict[str, list[Bar]] = {}
        self._day = dt.date(2026, 1, 2)

    def _next_bar(self, prev_close: float, day: dt.date) -> Bar:
        o = prev_close * (1 + self.rng.gauss(0, 0.005))
        c = o * (1 + self.rng.gauss(0, 0.02))
        h = max(o, c) * (1 + abs(self.rng.gauss(0, 0.008)))
        lo = min(o, c) * (1 - abs(self.rng.gauss(0, 0.008)))
        return Bar(day.isoformat(), round(o), round(h), round(lo), round(c))

    def _series(self, symbol: str) -> list[Bar]:
        if symbol not in self._bars:
            p = self.rng.uniform(20_000, 200_000)
            bars, day = [], self._day - dt.timedelta(days=60)
            for _ in range(60):
                day += dt.timedelta(days=1)
                bar = self._next_bar(p, day)
                bars.append(bar)
                p = bar.close
            self._bars[symbol] = bars
        return self._bars[symbol]

    def tick(self) -> None:
        """하루 진행."""
        self._day += dt.timedelta(days=1)
        for bars in self._bars.values():
            bars.append(self._next_bar(bars[-1].close, self._day))

    def get_price(self, symbol: str) -> float:
        return float(self._series(symbol)[-1].close)

    def get_daily_bars(self, symbol: str, count: int) -> list[Bar]:
        return [Bar(b.date, b.open, b.high, b.low, b.close) for b in self._series(symbol)[-count:]]

    def get_cash(self) -> float:
        return self.cash

    def get_positions(self) -> dict[str, Position]:
        return {k: Position(v.symbol, v.qty, v.avg_price) for k, v in self.positions.items()}

    def buy(self, symbol: str, qty: int) -> OrderResult:
        price = self.get_price(symbol)
        cost = price * qty * (1 + self.fee_rate)
        if qty <= 0 or cost > self.cash:
            return OrderResult(False, symbol, "buy", qty, price, message="잔고 부족", status="rejected")
        self.cash -= cost
        pos = self.positions.get(symbol)
        if pos:
            total = pos.qty + qty
            pos.avg_price = (pos.avg_price * pos.qty + price * qty) / total
            pos.qty = total
        else:
            self.positions[symbol] = Position(symbol, qty, price)
        return OrderResult(True, symbol, "buy", qty, price, order_id="SIM",
                           filled_qty=qty, status="filled")

    def sell(self, symbol: str, qty: int) -> OrderResult:
        price = self.get_price(symbol)
        pos = self.positions.get(symbol)
        if not pos or qty <= 0 or qty > pos.qty:
            return OrderResult(False, symbol, "sell", qty, price, message="보유수량 부족",
                               status="rejected")
        self.cash += price * qty * (1 - self.fee_rate - self.tax_rate)
        pos.qty -= qty
        if pos.qty == 0:
            del self.positions[symbol]
        return OrderResult(True, symbol, "sell", qty, price, order_id="SIM",
                           filled_qty=qty, status="filled")

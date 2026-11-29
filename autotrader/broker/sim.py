"""API 키 없이 돌려볼 수 있는 가상 브로커 (랜덤워크 시세)."""
from __future__ import annotations

import random

from .base import Broker, OrderResult, Position


class SimBroker(Broker):
    def __init__(self, cash: float = 10_000_000, seed: int | None = None,
                 fee_rate: float = 0.00015, tax_rate: float = 0.0018):
        self.cash = cash
        self.fee_rate = fee_rate
        self.tax_rate = tax_rate  # 매도 시 거래세
        self.rng = random.Random(seed)
        self.positions: dict[str, Position] = {}
        self._history: dict[str, list[float]] = {}

    def _series(self, symbol: str) -> list[float]:
        if symbol not in self._history:
            p = self.rng.uniform(20_000, 200_000)
            hist = []
            for _ in range(60):
                p *= 1 + self.rng.gauss(0, 0.02)
                hist.append(round(p))
            self._history[symbol] = hist
        return self._history[symbol]

    def tick(self) -> None:
        """시세를 한 스텝 진행."""
        for hist in self._history.values():
            hist.append(round(hist[-1] * (1 + self.rng.gauss(0, 0.02))))

    def get_price(self, symbol: str) -> float:
        return float(self._series(symbol)[-1])

    def get_daily_closes(self, symbol: str, count: int) -> list[float]:
        return [float(x) for x in self._series(symbol)[-count:]]

    def get_cash(self) -> float:
        return self.cash

    def get_positions(self) -> dict[str, Position]:
        return {k: Position(v.symbol, v.qty, v.avg_price) for k, v in self.positions.items()}

    def buy(self, symbol: str, qty: int) -> OrderResult:
        price = self.get_price(symbol)
        cost = price * qty * (1 + self.fee_rate)
        if qty <= 0 or cost > self.cash:
            return OrderResult(False, symbol, "buy", qty, price, message="잔고 부족")
        self.cash -= cost
        pos = self.positions.get(symbol)
        if pos:
            total = pos.qty + qty
            pos.avg_price = (pos.avg_price * pos.qty + price * qty) / total
            pos.qty = total
        else:
            self.positions[symbol] = Position(symbol, qty, price)
        return OrderResult(True, symbol, "buy", qty, price, order_id="SIM")

    def sell(self, symbol: str, qty: int) -> OrderResult:
        price = self.get_price(symbol)
        pos = self.positions.get(symbol)
        if not pos or qty <= 0 or qty > pos.qty:
            return OrderResult(False, symbol, "sell", qty, price, message="보유수량 부족")
        self.cash += price * qty * (1 - self.fee_rate - self.tax_rate)
        pos.qty -= qty
        if pos.qty == 0:
            del self.positions[symbol]
        return OrderResult(True, symbol, "sell", qty, price, order_id="SIM")

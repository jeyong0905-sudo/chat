"""리스크 관리: 손절/익절, 종목당 한도, 일일 손실·주문 횟수 제한."""
from __future__ import annotations

import datetime as dt

from .broker.base import Position
from .config import RiskConfig

FEE_RATE = 0.00015  # 매수·매도 수수료 (증권사마다 다름)
TAX_RATE = 0.0018   # 매도 시 거래세


def net_pnl(avg_price: float, sell_price: float, qty: int) -> float:
    """수수료·세금을 뺀 실현손익. 이익이면 +, 손실이면 -."""
    return (sell_price * (1 - FEE_RATE - TAX_RATE) - avg_price * (1 + FEE_RATE)) * qty


class RiskManager:
    def __init__(self, cfg: RiskConfig):
        self.cfg = cfg
        self._day = dt.date.today()
        self.realized_pnl = 0.0
        self.orders_today = 0

    def _roll(self, today: dt.date | None = None) -> None:
        today = today or dt.date.today()
        if today != self._day:
            self._day, self.realized_pnl, self.orders_today = today, 0.0, 0

    def exit_reason(self, pos: Position, price: float) -> str | None:
        change = price / pos.avg_price - 1
        if change <= -self.cfg.stop_loss_pct:
            return f"손절 {change:.2%}"
        if change >= self.cfg.take_profit_pct:
            return f"익절 {change:.2%}"
        return None

    def can_order(self) -> bool:
        self._roll()
        return self.orders_today < self.cfg.max_orders_per_day

    def can_buy(self) -> tuple[bool, str]:
        self._roll()
        if self.realized_pnl <= -self.cfg.daily_loss_limit_krw:
            return False, "일일 손실 한도 도달"
        if not self.can_order():
            return False, "일일 주문 횟수 초과"
        return True, ""

    def buy_qty(self, price: float, cash: float, held_value: float = 0.0) -> int:
        budget = min(self.cfg.max_position_krw - held_value, cash * 0.99)
        return max(int(budget // price), 0)

    def record_order(self) -> None:
        self._roll()
        self.orders_today += 1

    def record_sell(self, pos: Position, price: float, qty: int) -> float:
        """실현손익(수수료·세금 차감)을 누적하고 그 값을 돌려준다."""
        self._roll()
        pnl = net_pnl(pos.avg_price, price, qty)
        self.realized_pnl += pnl
        return pnl

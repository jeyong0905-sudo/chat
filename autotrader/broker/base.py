from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, replace


@dataclass
class Bar:
    date: str
    open: float
    high: float
    low: float
    close: float


@dataclass
class Position:
    symbol: str
    qty: int
    avg_price: float


@dataclass
class OrderResult:
    ok: bool                 # 주문 접수 성공 여부
    symbol: str
    side: str                # buy | sell
    qty: int                 # 주문 수량
    price: float             # 체결 확인 전: 주문 직전 현재가 / 확인 후: 평균 체결가
    order_id: str = ""
    message: str = ""
    filled_qty: int = 0
    status: str = "submitted"  # submitted | filled | partial | unfilled | rejected


class Broker(ABC):
    @abstractmethod
    def get_price(self, symbol: str) -> float: ...

    @abstractmethod
    def get_daily_bars(self, symbol: str, count: int) -> list[Bar]:
        """오래된 것 → 최신 순서의 일봉. 장중이면 마지막 봉이 오늘(진행 중)."""

    def get_daily_closes(self, symbol: str, count: int) -> list[float]:
        return [b.close for b in self.get_daily_bars(symbol, count)]

    @abstractmethod
    def get_cash(self) -> float: ...

    @abstractmethod
    def get_positions(self) -> dict[str, Position]: ...

    @abstractmethod
    def buy(self, symbol: str, qty: int) -> OrderResult: ...

    @abstractmethod
    def sell(self, symbol: str, qty: int) -> OrderResult: ...

    def wait_fill(self, res: OrderResult, timeout: float = 10.0) -> OrderResult:
        """주문 체결을 확인해 filled_qty/price/status를 채워 돌려준다. 기본: 즉시 전량 체결."""
        if not res.ok:
            return replace(res, status="rejected")
        return replace(res, filled_qty=res.qty, status="filled")

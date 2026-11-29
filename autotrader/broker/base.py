from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Position:
    symbol: str
    qty: int
    avg_price: float


@dataclass
class OrderResult:
    ok: bool
    symbol: str
    side: str        # buy | sell
    qty: int
    price: float     # 시장가면 체결 추정가(현재가)
    order_id: str = ""
    message: str = ""


class Broker(ABC):
    @abstractmethod
    def get_price(self, symbol: str) -> float: ...

    @abstractmethod
    def get_daily_closes(self, symbol: str, count: int) -> list[float]:
        """오래된 것 → 최신 순서의 일봉 종가."""

    @abstractmethod
    def get_cash(self) -> float: ...

    @abstractmethod
    def get_positions(self) -> dict[str, Position]: ...

    @abstractmethod
    def buy(self, symbol: str, qty: int) -> OrderResult: ...

    @abstractmethod
    def sell(self, symbol: str, qty: int) -> OrderResult: ...

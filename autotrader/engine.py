"""자동매매 루프."""
from __future__ import annotations

import csv
import datetime as dt
import logging
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from .broker import Broker, SimBroker
from .config import Config
from .notify import Notifier
from .risk import RiskManager
from .strategy import MACrossStrategy, Signal

log = logging.getLogger("autotrader")
KST = ZoneInfo("Asia/Seoul")


def market_open(now: dt.datetime | None = None, holidays: set[str] | frozenset = frozenset()) -> bool:
    """정규장(평일 09:00~15:20; 15:20 이후 동시호가는 피함). holidays에 있는 날은 휴장."""
    now = now or dt.datetime.now(KST)
    if now.weekday() >= 5 or now.date().isoformat() in holidays:
        return False
    return dt.time(9, 0) <= now.time() < dt.time(15, 20)


class TradingEngine:
    def __init__(self, cfg: Config, broker: Broker, trade_log: str = "trades.csv",
                 notifier: Notifier | None = None):
        self.cfg = cfg
        self.broker = broker
        self.strategy = MACrossStrategy(cfg.strategy)
        self.risk = RiskManager(cfg.risk)
        self.trade_log = Path(trade_log)
        self.notifier = notifier or Notifier()
        self.holidays = set(cfg.holidays)

    def _log_trade(self, side: str, symbol: str, qty: int, price: float, reason: str, ok: bool,
                   msg: str = "") -> None:
        new = not self.trade_log.exists()
        with self.trade_log.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["time", "side", "symbol", "qty", "price", "reason", "ok", "message"])
            w.writerow([dt.datetime.now(KST).isoformat(timespec="seconds"),
                        side, symbol, qty, price, reason, ok, msg])

    def _execute(self, side: str, symbol: str, qty: int, price: float, reason: str) -> None:
        tag = "[DRY-RUN] " if self.cfg.dry_run else ""
        log.info("%s%s %s %d주 @ %s원 (%s)", tag, side.upper(), symbol, qty, f"{price:,.0f}", reason)
        if self.cfg.dry_run:
            self._log_trade(side, symbol, qty, price, reason, True, "dry-run")
            return
        pos = self.broker.get_positions().get(symbol)
        res = self.broker.buy(symbol, qty) if side == "buy" else self.broker.sell(symbol, qty)
        self.risk.record_order()
        if res.ok and side == "sell" and pos:
            self.risk.record_sell(pos, res.price, qty)
        if res.ok:
            kind = "매수" if side == "buy" else "매도"
            self.notifier.send(f"[{kind}] {symbol} {qty}주 @ {res.price:,.0f}원 ({reason})")
        else:
            log.warning("주문 실패 %s %s: %s", side, symbol, res.message)
            self.notifier.send(f"[주문 실패] {side} {symbol} {qty}주: {res.message}")
        self._log_trade(side, symbol, qty, res.price, reason, res.ok, res.message)

    def step(self) -> None:
        positions = self.broker.get_positions()
        cash = self.broker.get_cash()
        for symbol in self.cfg.symbols:
            try:
                self._step_symbol(symbol, positions, cash)
            except Exception:  # 한 종목 오류로 전체가 멈추지 않게
                log.exception("%s 처리 중 오류", symbol)
            cash = self.broker.get_cash() if not self.cfg.dry_run else cash

    def _step_symbol(self, symbol: str, positions, cash: float) -> None:
        if not self.risk.can_order():
            return
        price = self.broker.get_price(symbol)
        pos = positions.get(symbol)

        # 1) 손절/익절이 최우선
        if pos:
            reason = self.risk.exit_reason(pos, price)
            if reason:
                self._execute("sell", symbol, pos.qty, price, reason)
                return

        # 2) 전략 신호
        closes = self.broker.get_daily_closes(symbol, self.strategy.lookback)
        closes = closes[:-1] + [price] if closes else [price]  # 오늘 종가 자리에 현재가
        sig = self.strategy.signal(closes)
        log.debug("%s price=%.0f signal=%s", symbol, price, sig.value)

        if sig is Signal.SELL and pos:
            self._execute("sell", symbol, pos.qty, price, "데드크로스")
        elif sig is Signal.BUY:
            ok, why = self.risk.can_buy()
            if not ok:
                log.info("%s 매수 신호 무시: %s", symbol, why)
                return
            held = pos.qty * price if pos else 0.0
            qty = self.risk.buy_qty(price, cash, held)
            if qty > 0:
                self._execute("buy", symbol, qty, price, "골든크로스")

    def run(self, max_steps: int | None = None, ignore_hours: bool = False) -> None:
        log.info("자동매매 시작 broker=%s mode=%s symbols=%s dry_run=%s",
                 self.cfg.broker, self.cfg.mode, self.cfg.symbols, self.cfg.dry_run)
        steps = 0
        while max_steps is None or steps < max_steps:
            if ignore_hours or market_open(holidays=self.holidays):
                self.step()
                steps += 1
                if isinstance(self.broker, SimBroker):
                    self.broker.tick()
            else:
                log.debug("장 시간 아님 - 대기")
            if max_steps is not None and steps >= max_steps:
                break
            time.sleep(self.cfg.interval_sec)
        log.info("종료. 현금 %.0f, 보유 %s", self.broker.get_cash(), self.broker.get_positions())
        self.notifier.send("자동매매 종료")

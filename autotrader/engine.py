"""자동매매 루프."""
from __future__ import annotations

import csv
import datetime as dt
import logging
import threading
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from .broker import Broker, SimBroker
from .broker.base import Bar
from .config import Config
from .fmt import pnl_text, signed_won
from .notify import Notifier
from .risk import RiskManager
from .strategy import Signal, make_strategy

log = logging.getLogger("autotrader")
KST = ZoneInfo("Asia/Seoul")
CLOSEOUT_TIME = dt.time(15, 10)  # 당일 청산 전략은 이 시각 이후 매도, 신규 매수 중단
TRADE_FIELDS = ["time", "side", "symbol", "qty", "filled_qty", "price", "status", "reason",
                "order_id", "message", "pnl"]


def now_kst() -> dt.datetime:
    return dt.datetime.now(KST)


def market_open(now: dt.datetime | None = None, holidays: set[str] | frozenset = frozenset()) -> bool:
    """정규장(평일 09:00~15:20; 15:20 이후 동시호가는 피함). holidays에 있는 날은 휴장."""
    now = now or now_kst()
    if now.weekday() >= 5 or now.date().isoformat() in holidays:
        return False
    return dt.time(9, 0) <= now.time() < dt.time(15, 20)


class TradingEngine:
    def __init__(self, cfg: Config, broker: Broker, trade_log: str = "trades.csv",
                 notifier: Notifier | None = None):
        self.cfg = cfg
        self.broker = broker
        self.strategy = make_strategy(cfg.strategy)
        self.risk = RiskManager(cfg.risk)
        self.trade_log = Path(trade_log)
        self.notifier = notifier or Notifier()
        self.holidays = set(cfg.holidays)
        self.buying_enabled = threading.Event()
        self.buying_enabled.set()
        self.snapshot: dict = {}
        self.equity_history: list[tuple[str, float]] = []
        self._signals: dict[str, dict] = {}
        self._prices: dict[str, float] = {}
        self._entered_today: tuple[dt.date, set[str]] = (dt.date.min, set())
        self._sim_day = 0

    # ---------- 기록 ----------
    def _log_trade(self, row: dict) -> None:
        if self.trade_log.exists():
            with self.trade_log.open(encoding="utf-8") as f:
                header = f.readline().strip().split(",")
            if header != TRADE_FIELDS:  # 예전 형식 파일은 옆으로 치워 둔다
                self.trade_log.rename(self.trade_log.with_suffix(".old.csv"))
        new = not self.trade_log.exists()
        with self.trade_log.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=TRADE_FIELDS)
            if new:
                w.writeheader()
            w.writerow({k: row.get(k, "") for k in TRADE_FIELDS})

    def recent_trades(self, n: int = 100) -> list[dict]:
        if not self.trade_log.exists():
            return []
        with self.trade_log.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        return rows[-n:][::-1]

    # ---------- 주문 ----------
    def _execute(self, side: str, symbol: str, qty: int, price: float, reason: str) -> None:
        kind = "매수" if side == "buy" else "매도"
        stamp = now_kst().isoformat(timespec="seconds")
        if self.cfg.dry_run:
            log.info("[DRY-RUN] %s %s %d주 @ %s원 (%s)", kind, symbol, qty, f"{price:,.0f}", reason)
            self._log_trade(dict(time=stamp, side=side, symbol=symbol, qty=qty, filled_qty=0,
                                 price=price, status="dry-run", reason=reason))
            return

        pos = self.broker.get_positions().get(symbol)
        res = self.broker.buy(symbol, qty) if side == "buy" else self.broker.sell(symbol, qty)
        self.risk.record_order()
        res = self.broker.wait_fill(res)

        pnl_note = ""
        if res.filled_qty > 0 and side == "sell" and pos:
            pnl = self.risk.record_sell(pos, res.price, res.filled_qty)
            pct = pnl / (pos.avg_price * res.filled_qty) if pos.avg_price else 0.0
            pnl_note = (f" | 손익 {pnl_text(pnl, pct)} | 오늘 누적 "
                        f"{signed_won(self.risk.realized_pnl)}")

        if res.status == "filled":
            log.info("%s 체결 %s %d주 @ %s원 (%s)%s", kind, symbol, res.filled_qty,
                     f"{res.price:,.0f}", reason, pnl_note)
            self.notifier.send(f"[{kind}] {symbol} {res.filled_qty}주 @ {res.price:,.0f}원 "
                               f"({reason}){pnl_note}")
        elif res.status in ("partial", "unfilled"):
            log.warning("%s 미체결 %s: %d/%d주 (주문번호 %s)", kind, symbol, res.filled_qty, qty,
                        res.order_id)
            self.notifier.send(f"[{kind} 미체결] {symbol} {res.filled_qty}/{qty}주 체결 "
                               f"(주문번호 {res.order_id}) - HTS/MTS에서 확인하세요")
        else:
            log.warning("주문 실패 %s %s: %s", side, symbol, res.message)
            self.notifier.send(f"[주문 실패] {kind} {symbol} {qty}주: {res.message}")

        self._log_trade(dict(time=stamp, side=side, symbol=symbol, qty=qty,
                             filled_qty=res.filled_qty, price=round(res.price, 2),
                             status=res.status, reason=reason, order_id=res.order_id,
                             message=res.message,
                             pnl=round(pnl) if pnl_note else ""))

    # ---------- 한 사이클 ----------
    def _entered(self, today: dt.date) -> set[str]:
        if self._entered_today[0] != today:
            self._entered_today = (today, set())
        return self._entered_today[1]

    def closeout(self, reason: str = "장 마감 청산") -> None:
        """당일 청산 전략용: 대상 종목 보유분 전량 매도."""
        for symbol, pos in self.broker.get_positions().items():
            if symbol in self.cfg.symbols:
                self._execute("sell", symbol, pos.qty, self.broker.get_price(symbol), reason)

    def step(self, now: dt.datetime | None = None, closing: bool = False) -> None:
        now = now or now_kst()
        positions = self.broker.get_positions()
        cash = self.broker.get_cash()
        for symbol in self.cfg.symbols:
            try:
                self._step_symbol(symbol, positions, cash, now, closing)
            except Exception as e:  # 한 종목 오류로 전체가 멈추지 않게
                log.exception("%s 처리 중 오류", symbol)
                self._signals[symbol] = {"signal": "ERROR", "note": str(e)[:200]}
            if not self.cfg.dry_run:
                cash = self.broker.get_cash()
        self.refresh_snapshot(now)

    def _step_symbol(self, symbol: str, positions, cash: float, now: dt.datetime,
                     closing: bool) -> None:
        price = self.broker.get_price(symbol)
        self._prices[symbol] = price
        pos = positions.get(symbol)
        bars = self.broker.get_daily_bars(symbol, self.strategy.lookback + 1)
        if bars:  # 오늘 봉에 현재가 반영
            t = bars[-1]
            bars[-1] = Bar(t.date, t.open, max(t.high, price), min(t.low, price), price)
        sig = self.strategy.signal(bars) if bars else Signal.HOLD
        self._signals[symbol] = {"signal": sig.value, "note": self.strategy.describe(bars),
                                 "time": now.isoformat(timespec="seconds")}

        if not self.risk.can_order():
            return

        # 1) 손절/익절이 최우선
        if pos:
            reason = self.risk.exit_reason(pos, price)
            if reason:
                self._execute("sell", symbol, pos.qty, price, reason)
                return
            if self.strategy.exit_at_close and closing:
                self._execute("sell", symbol, pos.qty, price, "장 마감 청산")
                return

        # 2) 전략 신호
        if sig is Signal.SELL and pos:
            self._execute("sell", symbol, pos.qty, price, f"{self.strategy.name} 매도신호")
        elif sig is Signal.BUY:
            if self.strategy.exit_at_close:
                if pos or closing or symbol in self._entered(now.date()):
                    return  # 당일 청산 전략: 하루 1회 진입
            if not self.buying_enabled.is_set():
                log.info("%s 매수 신호 무시: 신규 매수 중지 상태", symbol)
                return
            ok, why = self.risk.can_buy()
            if not ok:
                log.info("%s 매수 신호 무시: %s", symbol, why)
                return
            held = pos.qty * price if pos else 0.0
            qty = self.risk.buy_qty(price, cash, held)
            if qty > 0:
                self._execute("buy", symbol, qty, price, f"{self.strategy.name} 매수신호")
                if self.strategy.exit_at_close:
                    self._entered(now.date()).add(symbol)

    # ---------- 대시보드용 상태 ----------
    def refresh_snapshot(self, now: dt.datetime | None = None, fetch_prices: bool = False) -> None:
        now = now or now_kst()
        cash = self.broker.get_cash()
        rows, equity = [], cash
        for sym, p in self.broker.get_positions().items():
            price = self._prices.get(sym)
            if price is None or fetch_prices:
                try:
                    price = self.broker.get_price(sym)
                    self._prices[sym] = price
                except Exception:
                    price = p.avg_price
            value = price * p.qty
            equity += value
            rows.append({"symbol": sym, "qty": p.qty, "avg_price": p.avg_price, "price": price,
                         "value": value, "pnl": (price - p.avg_price) * p.qty,
                         "pnl_pct": price / p.avg_price - 1 if p.avg_price else 0})
        label = now.isoformat(timespec="seconds")
        if isinstance(self.broker, SimBroker):
            label = f"day {self._sim_day}"
        if not self.equity_history or self.equity_history[-1][0] != label:
            self.equity_history.append((label, equity))
            del self.equity_history[:-500]
        self.snapshot = {
            "time": now.isoformat(timespec="seconds"),
            "broker": self.cfg.broker, "mode": self.cfg.mode, "dry_run": self.cfg.dry_run,
            "strategy": self.strategy.name, "symbols": self.cfg.symbols,
            "market_open": market_open(now, self.holidays),
            "buying_enabled": self.buying_enabled.is_set(),
            "cash": cash, "equity": equity, "positions": rows,
            "signals": {s: self._signals.get(s, {}) | {"price": self._prices.get(s)}
                        for s in self.cfg.symbols},
            "realized_pnl_today": self.risk.realized_pnl,
            "orders_today": self.risk.orders_today,
            "max_orders_per_day": self.cfg.risk.max_orders_per_day,
            "equity_history": self.equity_history,
        }

    # ---------- 메인 루프 ----------
    def run(self, max_steps: int | None = None, ignore_hours: bool = False) -> None:
        log.info("자동매매 시작 broker=%s mode=%s strategy=%s symbols=%s dry_run=%s",
                 self.cfg.broker, self.cfg.mode, self.strategy.name, self.cfg.symbols,
                 self.cfg.dry_run)
        try:
            self.refresh_snapshot(fetch_prices=True)
        except Exception:
            log.exception("초기 상태 조회 실패")
        steps = 0
        is_sim = isinstance(self.broker, SimBroker)
        while max_steps is None or steps < max_steps:
            now = now_kst()
            if ignore_hours or market_open(now, self.holidays):
                if ignore_hours and self.strategy.exit_at_close and steps > 0:
                    self.closeout("익일 청산")  # sim: 한 스텝 = 하루
                closing = (not ignore_hours) and now.time() >= CLOSEOUT_TIME
                self.step(now, closing=closing)
                steps += 1
                if is_sim:
                    self.broker.tick()
                    self._sim_day += 1
            else:
                log.debug("장 시간 아님 - 대기")
                try:
                    self.refresh_snapshot(now)
                except Exception:
                    log.exception("상태 조회 실패")
            if max_steps is not None and steps >= max_steps:
                break
            time.sleep(self.cfg.interval_sec)
        log.info("종료. 현금 %.0f, 보유 %s", self.broker.get_cash(), self.broker.get_positions())
        self.notifier.send(f"자동매매 종료 | 오늘 실현손익 {signed_won(self.risk.realized_pnl)}")

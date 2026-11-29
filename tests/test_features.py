import dataclasses
import datetime as dt
import json
import urllib.error
import urllib.request

import pytest

from autotrader.backtest import backtest, load_bars, synthetic_bars
from autotrader.broker import Position, SimBroker
from autotrader.broker.base import Bar, OrderResult
from autotrader.broker.kis import KISBroker
from autotrader.config import Config, StrategyConfig
from autotrader.dashboard import start_dashboard
from autotrader.engine import KST, TradingEngine
from autotrader.strategy import (STRATEGIES, BollingerStrategy, BreakoutStrategy, Signal,
                                 make_strategy)


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)


def flat(closes):
    return [Bar(str(i), c, c, c, c) for i, c in enumerate(closes)]


# ---------- 전략 ----------
def test_bollinger_rebound_buy_and_upper_sell():
    s = BollingerStrategy(StrategyConfig(name="bollinger", bb_period=5, bb_k=1.0))
    assert s.signal(flat([100, 101, 99, 100, 100, 80, 99])) is Signal.BUY
    assert s.signal(flat([100, 100, 100, 100, 100, 120])) is Signal.SELL
    assert s.signal(flat([100, 101, 100, 101, 100, 101])) is Signal.HOLD


def test_breakout_target():
    s = BreakoutStrategy(StrategyConfig(name="breakout", breakout_k=0.5))
    y = Bar("1", 100, 110, 90, 105)
    assert s.target([y, Bar("2", 100, 100, 100, 100)]) == 110
    assert s.signal([y, Bar("2", 100, 112, 99, 111)]) is Signal.BUY
    assert s.signal([y, Bar("2", 100, 105, 99, 104)]) is Signal.HOLD


def test_unknown_strategy():
    with pytest.raises(ValueError):
        make_strategy(StrategyConfig(name="nope"))


@pytest.mark.parametrize("name", list(STRATEGIES))
def test_backtest_all_strategies(name):
    cfg = Config(strategy=StrategyConfig(name=name))
    res = backtest(synthetic_bars(400), cfg)
    assert res.end_value > 0 and res.strategy == name


def test_load_bars_csv_newest_first(tmp_path):
    p = tmp_path / "d.csv"
    p.write_text("날짜,시가,고가,저가,종가\n2026-01-03,11,12,10,\"1,100\"\n2026-01-02,9,10,8,9\n",
                 encoding="utf-8")
    b = load_bars(str(p))
    assert [x.date for x in b] == ["2026-01-02", "2026-01-03"]
    assert b[-1].close == 1100 and b[-1].high == 12


# ---------- 체결 확인 ----------
class PartialBroker(SimBroker):
    def wait_fill(self, res, timeout=10.0):
        return dataclasses.replace(res, filled_qty=0, status="unfilled", order_id="123")


def test_unfilled_order_is_reported(tmp_path):
    cfg = Config(symbols=["A"], interval_sec=0)
    b = PartialBroker(seed=3)
    b.positions["A"] = Position("A", 5, b.get_price("A") * 1.2)
    n = FakeNotifier()
    eng = TradingEngine(cfg, b, trade_log=str(tmp_path / "t.csv"), notifier=n)
    eng.step()
    assert any("미체결" in m for m in n.sent)
    assert eng.recent_trades()[0]["status"] == "unfilled"
    assert eng.risk.realized_pnl == 0  # 체결 안 됐으니 손익 기록 안 함


def make_kis(monkeypatch, rows_seq):
    k = KISBroker("key", "secret", "12345678-01", mode="paper", token_cache="/nonexistent/x")
    seq = iter(rows_seq)
    monkeypatch.setattr(k, "_order_rows", lambda odno: next(seq))
    monkeypatch.setattr("autotrader.broker.kis.time.sleep", lambda s: None)
    return k


def test_kis_wait_fill_filled(monkeypatch):
    k = make_kis(monkeypatch, [[], [{"odno": "0000123", "tot_ccld_qty": "10", "avg_prvs": "70100"}]])
    r = k.wait_fill(OrderResult(True, "005930", "buy", 10, 70000, order_id="123"), timeout=5)
    assert r.status == "filled" and r.filled_qty == 10 and r.price == 70100


def test_kis_wait_fill_partial(monkeypatch):
    rows = [{"odno": "123", "tot_ccld_qty": "4", "avg_prvs": "70000"}]
    k = make_kis(monkeypatch, [rows] * 100)
    r = k.wait_fill(OrderResult(True, "005930", "buy", 10, 70000, order_id="123"), timeout=0)
    assert r.status == "partial" and r.filled_qty == 4


def test_kis_rejected_not_polled(monkeypatch):
    k = make_kis(monkeypatch, [])
    r = k.wait_fill(OrderResult(False, "005930", "buy", 10, 70000, message="x"))
    assert r.status == "rejected"


# ---------- 당일 청산(변동성 돌파) ----------
def test_breakout_closes_at_end_of_day(tmp_path):
    cfg = Config(symbols=["A"], interval_sec=0, strategy=StrategyConfig(name="breakout"))
    b = SimBroker(seed=1)
    b.positions["A"] = Position("A", 3, b.get_price("A"))
    eng = TradingEngine(cfg, b, trade_log=str(tmp_path / "t.csv"), notifier=FakeNotifier())
    eng.step(dt.datetime(2026, 11, 30, 15, 12, tzinfo=KST), closing=True)
    assert "A" not in b.get_positions()
    assert eng.recent_trades()[0]["reason"] == "장 마감 청산"


def test_breakout_sim_run(tmp_path):
    cfg = Config(symbols=["A", "B"], interval_sec=0, strategy=StrategyConfig(name="breakout"))
    eng = TradingEngine(cfg, SimBroker(seed=5), trade_log=str(tmp_path / "t.csv"),
                        notifier=FakeNotifier())
    eng.run(max_steps=60, ignore_hours=True)
    trades = eng.recent_trades(500)
    assert any(t["side"] == "buy" for t in trades)
    assert any(t["reason"] == "익일 청산" for t in trades)


# ---------- 매수 중지 & 대시보드 ----------
def test_buying_disabled_blocks_buys_only(tmp_path):
    cfg = Config(symbols=["A", "B", "C"], interval_sec=0)
    eng = TradingEngine(cfg, SimBroker(seed=7), trade_log=str(tmp_path / "t.csv"),
                        notifier=FakeNotifier())
    eng.buying_enabled.clear()
    eng.run(max_steps=150, ignore_hours=True)
    assert all(t["side"] != "buy" for t in eng.recent_trades(1000))


@pytest.fixture
def dash(tmp_path):
    cfg = Config(symbols=["A", "B"], interval_sec=0)
    eng = TradingEngine(cfg, SimBroker(seed=7), trade_log=str(tmp_path / "t.csv"),
                        notifier=FakeNotifier())
    eng.run(max_steps=30, ignore_hours=True)
    srv = start_dashboard(eng, "127.0.0.1", 0)
    yield eng, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def req(url, method="GET", headers=None, body=None):
    r = urllib.request.Request(url, method=method, headers=headers or {},
                               data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_dashboard_pages(dash):
    eng, base = dash
    code, html = req(base + "/")
    assert code == 200 and "자동매매 대시보드" in html
    code, body = req(base + "/api/status")
    s = json.loads(body)
    assert code == 200 and s["strategy"] == "ma_cross" and len(s["equity_history"]) > 1
    assert set(s["signals"]) == {"A", "B"}
    code, body = req(base + "/api/trades")
    assert code == 200 and isinstance(json.loads(body), list)


def test_dashboard_toggle_requires_header(dash):
    eng, base = dash
    code, _ = req(base + "/api/buying", "POST", {"Content-Type": "application/json"},
                  {"enabled": False})
    assert code == 403 and eng.buying_enabled.is_set()
    code, _ = req(base + "/api/buying", "POST",
                  {"Content-Type": "application/json", "X-Autotrader": "1"}, {"enabled": False})
    assert code == 200 and not eng.buying_enabled.is_set()


def test_dashboard_rejects_foreign_host(dash):
    _, base = dash
    code, _ = req(base + "/api/status", headers={"Host": "evil.example.com"})
    assert code == 403


def test_dashboard_public_needs_token(tmp_path):
    eng = TradingEngine(Config(), SimBroker(), trade_log=str(tmp_path / "t.csv"))
    with pytest.raises(SystemExit):
        start_dashboard(eng, "0.0.0.0", 0, token="")


def test_dashboard_token(tmp_path):
    eng = TradingEngine(Config(symbols=["A"]), SimBroker(seed=1), trade_log=str(tmp_path / "t.csv"))
    srv = start_dashboard(eng, "127.0.0.1", 0, token="s3cret")
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert req(base + "/api/status")[0] == 401
        assert req(base + "/api/status?token=s3cret")[0] == 200
        assert req(base + "/api/status", headers={"X-Token": "s3cret"})[0] == 200
    finally:
        srv.shutdown()


def test_parse_naver_xml_euckr():
    from autotrader.data import parse_naver_xml
    raw = ('<?xml version="1.0" encoding="EUC-KR" ?><protocol>'
           '<chartdata symbol="005930" name="삼성전자" count="2">'
           '<item data="20261126|172900|176700|170700|171500|13966982" />'
           '<item data="20261127|171200|179900|169000|179500|14293472" />'
           '</chartdata></protocol>').encode("euc-kr")
    name, bars = parse_naver_xml(raw)
    assert name == "삼성전자" and len(bars) == 2
    assert bars[-1] == Bar("2026-11-27", 171200, 179900, 169000, 179500)


def test_return_on_invested():
    res = backtest(synthetic_bars(300), Config())
    assert res.invested == 1_000_000
    assert abs(res.return_on_invested - (res.end_value - 10_000_000) / 1_000_000) < 1e-9

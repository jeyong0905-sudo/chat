import datetime as dt

from autotrader.backtest import backtest, synthetic_closes
from autotrader.broker import Position, SimBroker
from autotrader.config import Config, RiskConfig, StrategyConfig
from autotrader.engine import KST, TradingEngine, market_open
from autotrader.risk import RiskManager
from autotrader.broker.base import Bar
from autotrader.strategy import MACrossStrategy, Signal, rsi


def bars(closes):
    return [Bar(str(i), c, c, c, c) for i, c in enumerate(closes)]


def strat(s=2, l=4):
    return MACrossStrategy(StrategyConfig(short_window=s, long_window=l, rsi_overbought=101))


def test_golden_cross_buy():
    assert strat().signal(bars([10, 9, 8, 7, 6, 12])) is Signal.BUY


def test_dead_cross_sell():
    assert strat().signal(bars([6, 7, 8, 9, 10, 4])) is Signal.SELL


def test_not_enough_data_holds():
    assert strat().signal(bars([1, 2])) is Signal.HOLD


def test_rsi_bounds():
    assert rsi(list(range(1, 30))) == 100.0
    assert 0 <= rsi([5, 4, 6, 3, 7, 2, 8, 1, 9, 5, 4, 6, 3, 7, 2, 8]) <= 100


def test_stop_loss_and_take_profit():
    r = RiskManager(RiskConfig(stop_loss_pct=0.05, take_profit_pct=0.1))
    pos = Position("X", 10, 100)
    assert "손절" in r.exit_reason(pos, 94)
    assert "익절" in r.exit_reason(pos, 111)
    assert r.exit_reason(pos, 103) is None


def test_daily_loss_limit_blocks_buy():
    r = RiskManager(RiskConfig(daily_loss_limit_krw=1000))
    r.record_sell(Position("X", 10, 1000), 800, 10)  # -2000
    ok, why = r.can_buy()
    assert not ok and "손실" in why


def test_buy_qty_respects_position_cap():
    r = RiskManager(RiskConfig(max_position_krw=100_000))
    assert r.buy_qty(30_000, 10_000_000) == 3
    assert r.buy_qty(30_000, 10_000_000, held_value=90_000) == 0


def test_sim_broker_roundtrip():
    b = SimBroker(cash=1_000_000, seed=1)
    price = b.get_price("A")
    qty = int(500_000 // price)
    assert b.buy("A", qty).ok
    assert b.get_positions()["A"].qty == qty
    assert b.sell("A", qty).ok
    assert "A" not in b.get_positions()
    assert not b.sell("A", 1).ok


def test_market_hours():
    mon = dt.datetime(2026, 11, 30, 10, 0, tzinfo=KST)
    assert market_open(mon)
    assert not market_open(mon.replace(hour=8))
    assert not market_open(mon.replace(hour=15, minute=25))
    assert not market_open(dt.datetime(2026, 11, 29, 10, 0, tzinfo=KST))  # 일요일


def test_engine_runs_on_sim(tmp_path):
    cfg = Config(symbols=["A", "B", "C"], interval_sec=0)
    broker = SimBroker(seed=7)
    eng = TradingEngine(cfg, broker, trade_log=str(tmp_path / "t.csv"))
    eng.run(max_steps=200, ignore_hours=True)
    value = broker.get_cash() + sum(p.qty * broker.get_price(s)
                                    for s, p in broker.get_positions().items())
    assert value > 0
    assert (tmp_path / "t.csv").exists()


def test_engine_stop_loss_sells(tmp_path):
    cfg = Config(symbols=["A"], interval_sec=0)
    broker = SimBroker(seed=3)
    broker.positions["A"] = Position("A", 5, broker.get_price("A") * 1.2)  # 이미 -16%
    TradingEngine(cfg, broker, trade_log=str(tmp_path / "t.csv")).step()
    assert "A" not in broker.get_positions()


def test_dry_run_sends_no_orders(tmp_path):
    cfg = Config(symbols=["A"], interval_sec=0, dry_run=True)
    broker = SimBroker(seed=3)
    broker.positions["A"] = Position("A", 5, broker.get_price("A") * 1.2)
    TradingEngine(cfg, broker, trade_log=str(tmp_path / "t.csv")).step()
    assert broker.get_positions()["A"].qty == 5


def test_backtest_runs():
    res = backtest(synthetic_closes(300), Config())
    assert res.end_value > 0
    assert 0 <= res.max_drawdown < 1


def test_holiday_closed():
    xmas = dt.datetime(2026, 12, 25, 10, 0, tzinfo=KST)
    assert market_open(xmas)
    assert not market_open(xmas, holidays={"2026-12-25"})


def test_notifier_called_on_fill(tmp_path):
    sent = []

    class Fake:
        def send(self, text):
            sent.append(text)

    cfg = Config(symbols=["A"], interval_sec=0)
    broker = SimBroker(seed=3)
    broker.positions["A"] = Position("A", 5, broker.get_price("A") * 1.2)
    TradingEngine(cfg, broker, trade_log=str(tmp_path / "t.csv"), notifier=Fake()).step()
    assert sent and "[매도]" in sent[0] and "손절" in sent[0]


def test_notifier_disabled_without_env():
    from autotrader.notify import Notifier
    n = Notifier(token="", chat_id="")
    assert not n.enabled
    n.send("x")  # 예외 없이 무시

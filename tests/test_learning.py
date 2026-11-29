import json

from autotrader.backtest import backtest, synthetic_bars
from autotrader.broker import Position, SimBroker
from autotrader.config import Config, StrategyConfig
from autotrader.engine import TradingEngine
from autotrader.fmt import pnl_text, signed_pct, signed_won
from autotrader.optimize import optimize, save_best
from autotrader.risk import RiskManager, net_pnl
from autotrader.config import RiskConfig


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)


def test_signed_format():
    assert signed_won(12340.4) == "+12,340원"
    assert signed_won(-5000) == "-5,000원"
    assert signed_won(0.3) == "0원"
    assert signed_pct(0.0321) == "+3.21%"
    assert pnl_text(1000, 0.01) == "+1,000원 (+1.00%) 이익"
    assert pnl_text(-1000) == "-1,000원 손실"


def test_net_pnl_includes_costs():
    assert net_pnl(100, 100, 10) < 0           # 본전 가격에 팔아도 비용만큼 마이너스
    assert net_pnl(100, 110, 10) > 0
    r = RiskManager(RiskConfig())
    pnl = r.record_sell(Position("A", 10, 100), 90, 10)
    assert pnl < 0 and r.realized_pnl == pnl


def test_sell_message_shows_signed_pnl(tmp_path):
    cfg = Config(symbols=["A"], interval_sec=0)
    b = SimBroker(seed=3)
    b.positions["A"] = Position("A", 5, b.get_price("A") * 1.2)  # 손절 대상
    n = FakeNotifier()
    eng = TradingEngine(cfg, b, trade_log=str(tmp_path / "t.csv"), notifier=n)
    eng.step()
    assert "손익 -" in n.sent[0] and "손실" in n.sent[0]
    assert int(eng.recent_trades()[0]["pnl"]) < 0


def test_old_trade_log_is_rotated(tmp_path):
    log = tmp_path / "t.csv"
    log.write_text("time,side,symbol,qty,price,reason,ok,message\n1,buy,A,1,1,x,True,\n")
    cfg = Config(symbols=["A"], interval_sec=0)
    b = SimBroker(seed=3)
    b.positions["A"] = Position("A", 5, b.get_price("A") * 1.2)
    TradingEngine(cfg, b, trade_log=str(log), notifier=FakeNotifier()).step()
    assert (tmp_path / "t.old.csv").exists()
    assert log.read_text().splitlines()[0].endswith(",pnl")


def test_backtest_start_index_only_trades_after_start():
    bars = synthetic_bars(400)
    full = backtest(bars, Config())
    late = backtest(bars, Config(), start=300)
    assert late.trades <= full.trades


def test_optimize_finds_signed_rewards_and_saves(tmp_path):
    data = [synthetic_bars(400, seed=s) for s in (1, 2)]
    cur, results = optimize(data, Config(), ["ma_cross", "bollinger"], trials=20, seed=1)
    assert results
    assert results == sorted(results, key=lambda r: r.train_reward, reverse=True)
    assert all(r.train_trades >= 6 for r in results)
    assert any(r.train_reward < 0 for r in results) or any(r.train_reward > 0 for r in results)
    best = results[0]
    cfg_path = tmp_path / "c.json"
    cfg_path.write_text(json.dumps({"broker": "kis", "strategy": {"name": "x"}}))
    save_best(cfg_path, best)
    saved = json.loads(cfg_path.read_text())
    assert saved["broker"] == "kis"                       # 다른 설정 유지
    assert saved["strategy"]["name"] == best.strategy
    assert saved["risk"]["stop_loss_pct"] == best.risk["stop_loss_pct"]

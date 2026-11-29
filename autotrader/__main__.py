"""사용법:
  python -m autotrader run [--config config.json] [--steps N] [--ignore-hours] [--dashboard 8000]
  python -m autotrader fetch 005930 000660 [--days 750] [--out data]
  python -m autotrader backtest [--csv a.csv b.csv] [--strategy NAME | --compare]
  python -m autotrader balance
"""
from __future__ import annotations

import argparse
import dataclasses
import logging
import os
import sys

from .backtest import backtest, load_bars, synthetic_bars
from .broker import make_broker
from .config import load_config
from .engine import TradingEngine
from .strategy import STRATEGIES


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="autotrader", description="주식 자동매매")
    p.add_argument("--config", default="config.json")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="자동매매 실행")
    r.add_argument("--steps", type=int, help="N번 돌고 종료 (기본: 무한)")
    r.add_argument("--ignore-hours", action="store_true", help="장 시간 체크 무시 (sim 테스트용)")
    r.add_argument("--interval", type=int, help="반복 간격(초), config 값 덮어쓰기")
    r.add_argument("--strategy", choices=list(STRATEGIES), help="전략 덮어쓰기")
    r.add_argument("--dashboard", type=int, metavar="PORT", help="웹 대시보드 포트 (예: 8000)")
    r.add_argument("--dashboard-host", default="127.0.0.1",
                   help="0.0.0.0이면 외부 접속 허용 (AUTOTRADER_DASHBOARD_TOKEN 필요)")
    r.add_argument("--i-understand-real-money", action="store_true",
                   help="mode=real 일 때 반드시 필요")

    b = sub.add_parser("backtest", help="백테스트")
    b.add_argument("--csv", nargs="+", help="date,open,high,low,close CSV (없으면 합성 데이터)")
    b.add_argument("--strategy", choices=list(STRATEGIES), help="전략 덮어쓰기")
    b.add_argument("--compare", action="store_true", help="모든 전략 비교")
    b.add_argument("--cash", type=float, default=10_000_000)

    sub.add_parser("balance", help="잔고 조회")

    f = sub.add_parser("fetch", help="과거 일봉 CSV 다운로드 (네이버 금융)")
    f.add_argument("symbols", nargs="+", help="종목코드 6자리")
    f.add_argument("--days", type=int, default=750, help="영업일 수 (기본 750 ≈ 3년)")
    f.add_argument("--out", default="data", help="저장 폴더")

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(args.config)
    if getattr(args, "strategy", None):
        cfg.strategy = dataclasses.replace(cfg.strategy, name=args.strategy)

    if args.cmd == "fetch":
        from .data import fetch_daily, save_bars
        for sym in args.symbols:
            name, bars = fetch_daily(sym, args.days)
            path = os.path.join(args.out, f"{sym}.csv")
            save_bars(bars, path)
            print(f"{sym} {name}: {len(bars)}일 ({bars[0].date} ~ {bars[-1].date}) → {path}")
        return 0

    if args.cmd == "backtest":
        datasets = [(p, load_bars(p)) for p in args.csv] if args.csv else [("합성 데이터", synthetic_bars())]
        names = list(STRATEGIES) if args.compare else [cfg.strategy.name]
        for label, bars in datasets:
            print(f"== {label} ({bars[0].date} ~ {bars[-1].date}, {len(bars)}일)")
            for name in names:
                c = dataclasses.replace(cfg, strategy=dataclasses.replace(cfg.strategy, name=name))
                print("  " + backtest(bars, c, args.cash).summary())
        return 0

    broker = make_broker(cfg)

    if args.cmd == "balance":
        print(f"예수금: {broker.get_cash():,.0f}원")
        for pos in broker.get_positions().values():
            print(f"  {pos.symbol}: {pos.qty}주 (평단 {pos.avg_price:,.0f})")
        return 0

    if cfg.broker == "kis" and cfg.is_real and not args.i_understand_real_money:
        print("실전투자 모드입니다. 실제 돈으로 주문이 나갑니다.\n"
              "계속하려면 --i-understand-real-money 를 붙여서 실행하세요.", file=sys.stderr)
        return 2

    if args.interval is not None:
        cfg.interval_sec = args.interval
    engine = TradingEngine(cfg, broker)
    if args.dashboard:
        from .dashboard import start_dashboard
        start_dashboard(engine, args.dashboard_host, args.dashboard,
                        os.environ.get("AUTOTRADER_DASHBOARD_TOKEN", ""))
    try:
        engine.run(max_steps=args.steps, ignore_hours=args.ignore_hours)
    except KeyboardInterrupt:
        logging.info("사용자 중단")
    except Exception as e:
        engine.notifier.send(f"[오류로 중단] {e}")
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())

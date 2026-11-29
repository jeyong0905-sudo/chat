"""사용법:
  python -m autotrader run [--config config.json] [--steps N] [--ignore-hours]
  python -m autotrader backtest [--csv data.csv]
  python -m autotrader balance
"""
from __future__ import annotations

import argparse
import logging
import sys

from .backtest import backtest, load_closes, synthetic_closes
from .broker import make_broker
from .config import load_config
from .engine import TradingEngine


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="autotrader", description="주식 자동매매")
    p.add_argument("--config", default="config.json")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="자동매매 실행")
    r.add_argument("--steps", type=int, help="N번 돌고 종료 (기본: 무한)")
    r.add_argument("--ignore-hours", action="store_true", help="장 시간 체크 무시 (sim 테스트용)")
    r.add_argument("--interval", type=int, help="반복 간격(초), config 값 덮어쓰기")
    r.add_argument("--i-understand-real-money", action="store_true",
                   help="mode=real 일 때 반드시 필요")

    b = sub.add_parser("backtest", help="백테스트")
    b.add_argument("--csv", help="date,close 컬럼 CSV (없으면 합성 데이터)")
    b.add_argument("--cash", type=float, default=10_000_000)

    sub.add_parser("balance", help="잔고 조회")

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(args.config)

    if args.cmd == "backtest":
        closes = load_closes(args.csv) if args.csv else synthetic_closes()
        print(backtest(closes, cfg, args.cash).summary())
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

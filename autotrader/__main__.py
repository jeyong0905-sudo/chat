"""사용법:
  python -m autotrader run [--config config.json] [--steps N] [--ignore-hours] [--dashboard 8000]
  python -m autotrader fetch 005930 000660 [--days 750] [--out data]
  python -m autotrader backtest [--csv a.csv b.csv] [--strategy NAME | --compare]
  python -m autotrader optimize --csv data/*.csv [--trials 300] [--save]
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

    o = sub.add_parser("optimize", help="보상(이익+/손실-) 점수로 최적 설정 자동 탐색")
    o.add_argument("--csv", nargs="+", required=True, help="학습에 쓸 일봉 CSV들")
    o.add_argument("--strategy", choices=list(STRATEGIES) + ["all"], default="all")
    o.add_argument("--trials", type=int, default=300, help="시험해 볼 설정 개수")
    o.add_argument("--train-ratio", type=float, default=0.7, help="학습 구간 비율")
    o.add_argument("--seed", type=int, default=0)
    o.add_argument("--save", action="store_true",
                   help="1등 설정을 config 파일에 저장 (시험 점수가 플러스일 때만)")

    f = sub.add_parser("fetch", help="과거 일봉 CSV 다운로드 (네이버 금융)")
    f.add_argument("symbols", nargs="+", help="종목코드 6자리")
    f.add_argument("--days", type=int, default=750, help="영업일 수 (기본 750 ≈ 3년)")
    f.add_argument("--out", default="data", help="저장 폴더")

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(args.config)
    if getattr(args, "strategy", None) and args.strategy != "all":
        cfg.strategy = dataclasses.replace(cfg.strategy, name=args.strategy)

    if args.cmd == "fetch":
        from .data import fetch_daily, save_bars
        for sym in args.symbols:
            name, bars = fetch_daily(sym, args.days)
            path = os.path.join(args.out, f"{sym}.csv")
            save_bars(bars, path)
            print(f"{sym} {name}: {len(bars)}일 ({bars[0].date} ~ {bars[-1].date}) → {path}")
        return 0

    if args.cmd == "optimize":
        return _optimize(args, cfg)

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


def _optimize(args, cfg) -> int:
    from .fmt import signed_won
    from .optimize import optimize, save_best

    datasets = [load_bars(p) for p in args.csv]
    names = list(STRATEGIES) if args.strategy == "all" else [args.strategy]
    print(f"학습 중… 종목 {len(datasets)}개, 설정 {args.trials}개 시험 "
          f"(앞 {args.train_ratio:.0%} 학습 / 뒤 {1 - args.train_ratio:.0%} 시험)")
    print("점수 = 종목별 100만 원씩 매매했을 때 손익 합계 (이익이면 +, 손실이면 -)\n")
    cur, results = optimize(datasets, cfg, names, args.trials, args.train_ratio, args.seed)
    if not results:
        print("시험할 수 있는 설정이 없습니다 (데이터가 너무 짧음)")
        return 1
    print(cur.line())
    print("\n학습 점수 상위 5개:")
    for i, r in enumerate(results[:5], 1):
        print(f" {i}. {r.line()}")

    best = results[0]
    print()
    if best.test_reward <= 0:
        print(f"⚠️  1등 설정도 처음 보는 시험 구간에서 {signed_won(best.test_reward)} → "
              "과거에만 맞춘 설정일 가능성이 큽니다. 실전에 쓰지 마세요.")
    elif best.test_reward < cur.test_reward:
        print(f"⚠️  1등 설정의 시험 점수({signed_won(best.test_reward)})가 현재 설정"
              f"({signed_won(cur.test_reward)})보다 낮습니다. 바꿀 이유가 없습니다.")
    else:
        print(f"✅ 1등 설정이 시험 구간에서도 {signed_won(best.test_reward)} "
              f"(현재 설정 {signed_won(cur.test_reward)})")

    if args.save:
        if best.test_reward <= 0 or best.test_reward < cur.test_reward:
            print("저장하지 않았습니다 (시험 점수가 플러스이면서 현재 설정보다 좋아야 저장).")
            return 1
        save_best(args.config, best)
        print(f"{args.config}에 저장했습니다. 모의투자로 먼저 확인하세요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

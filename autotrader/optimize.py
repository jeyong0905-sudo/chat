"""보상 기반 자동 학습(파라미터 탐색).

과거 데이터로 수많은 설정을 시험 매매해 보고,
  번 돈만큼 + 점수(보상), 잃은 돈만큼 - 점수(벌점)
를 매겨 점수가 가장 높은 설정을 찾는다.

과거에만 잘 맞는 '벼락치기 암기'(과최적화)를 막기 위해 데이터를 둘로 나눈다.
  - 학습 구간(앞 70%): 여기서만 점수를 보고 설정을 고른다
  - 시험 구간(뒤 30%): 고른 설정을 처음 보는 데이터로 채점한다
시험 점수가 마이너스면 그 설정은 쓰지 말라고 경고한다.
"""
from __future__ import annotations

import dataclasses
import json
import random
from dataclasses import dataclass
from pathlib import Path

from .backtest import backtest
from .broker.base import Bar
from .config import Config
from .fmt import signed_won

# 전략별로 시험해 볼 값들
STRATEGY_SPACE: dict[str, dict[str, list]] = {
    "ma_cross": {"short_window": [3, 5, 7, 10, 15], "long_window": [20, 30, 40, 60],
                 "rsi_overbought": [60, 65, 70, 75, 80, 101]},
    "bollinger": {"bb_period": [10, 15, 20, 30, 40], "bb_k": [1.5, 1.8, 2.0, 2.3, 2.5, 3.0]},
    "breakout": {"breakout_k": [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0]},
}
RISK_SPACE: dict[str, list] = {
    "stop_loss_pct": [0.03, 0.05, 0.07, 0.10, 0.15],
    "take_profit_pct": [0.05, 0.10, 0.15, 0.20, 0.30, 1.0],
}


@dataclass
class Trial:
    strategy: str
    params: dict            # strategy.* 값
    risk: dict              # risk.* 값
    train_reward: float     # 학습 구간 점수(원): 이익 +, 손실 -
    test_reward: float      # 시험 구간 점수(원)
    train_trades: int
    test_trades: int
    label: str = ""

    def line(self) -> str:
        p = ", ".join(f"{k}={v}" for k, v in {**self.params, **self.risk}.items())
        tag = f"{self.label} " if self.label else ""
        return (f"{tag}[{self.strategy}] 학습 점수 {signed_won(self.train_reward):>12} | "
                f"시험 점수 {signed_won(self.test_reward):>12} | "
                f"거래 {self.train_trades}/{self.test_trades}회 | {p}")


def _apply(cfg: Config, name: str, params: dict, risk: dict) -> Config:
    return dataclasses.replace(
        cfg, strategy=dataclasses.replace(cfg.strategy, name=name, **params),
        risk=dataclasses.replace(cfg.risk, **risk))


def evaluate(datasets: list[list[Bar]], cfg: Config, train_ratio: float,
             cash: float = 10_000_000) -> tuple[float, float, int, int]:
    """모든 종목의 손익을 더한 점수. (학습점수, 시험점수, 학습거래수, 시험거래수)"""
    tr = te = 0.0
    tr_n = te_n = 0
    for bars in datasets:
        split = int(len(bars) * train_ratio)
        a = backtest(bars[:split], cfg, cash)
        b = backtest(bars, cfg, cash, start=split)
        tr += a.end_value - a.start_cash
        te += b.end_value - b.start_cash
        tr_n += a.trades
        te_n += b.trades
    return tr, te, tr_n, te_n


def _valid(name: str, params: dict) -> bool:
    return not (name == "ma_cross" and params["short_window"] >= params["long_window"])


def optimize(datasets: list[list[Bar]], base: Config, strategies: list[str],
             trials: int = 200, train_ratio: float = 0.7, seed: int = 0,
             min_trades_per_symbol: int = 3) -> tuple[Trial, list[Trial]]:
    """(현재 설정 결과, 학습 점수 순으로 정렬된 후보들)

    학습 구간 거래가 종목당 min_trades_per_symbol회 미만인 설정은 버린다.
    몇 번 안 되는 거래로 얻은 높은 점수는 실력보다 운일 가능성이 크기 때문.
    """
    min_trades = min_trades_per_symbol * len(datasets)
    rng = random.Random(seed)
    cur = Trial(base.strategy.name, {}, {}, *evaluate(datasets, base, train_ratio),
                label="현재 설정")
    seen, results = set(), []
    per = max(1, trials // len(strategies))
    for name in strategies:
        space = STRATEGY_SPACE[name]
        for _ in range(per * 3):  # 중복·무효 조합을 건너뛸 여유
            if sum(r.strategy == name for r in results) >= per:
                break
            params = {k: rng.choice(v) for k, v in space.items()}
            risk = {k: rng.choice(v) for k, v in RISK_SPACE.items()}
            key = (name, tuple(sorted(params.items())), tuple(sorted(risk.items())))
            if key in seen or not _valid(name, params):
                continue
            seen.add(key)
            tr, te, tn, en = evaluate(datasets, _apply(base, name, params, risk), train_ratio)
            if tn < min_trades:
                continue
            results.append(Trial(name, params, risk, tr, te, tn, en))
    results.sort(key=lambda r: r.train_reward, reverse=True)
    return cur, results


def save_best(path: str | Path, best: Trial) -> None:
    """config.json의 strategy/risk 값만 바꿔 저장 (다른 설정은 유지)."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data.setdefault("strategy", {}).update({"name": best.strategy, **best.params})
    data.setdefault("risk", {}).update(best.risk)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

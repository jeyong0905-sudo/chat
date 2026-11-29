"""설정 로딩: config.json + 환경변수(비밀값)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class StrategyConfig:
    name: str = "ma_cross"      # ma_cross | bollinger | breakout
    # ma_cross
    short_window: int = 5
    long_window: int = 20
    rsi_period: int = 14
    rsi_overbought: float = 70.0  # 이 이상이면 매수 신호 무시
    # bollinger
    bb_period: int = 20
    bb_k: float = 2.0
    # breakout (변동성 돌파)
    breakout_k: float = 0.5


@dataclass
class RiskConfig:
    max_position_krw: int = 1_000_000   # 종목당 최대 투자금
    stop_loss_pct: float = 0.05         # 평단 대비 -5% 손절
    take_profit_pct: float = 0.10       # 평단 대비 +10% 익절
    daily_loss_limit_krw: int = 300_000  # 하루 실현손실 한도 → 넘으면 당일 매수 중단
    max_orders_per_day: int = 20


@dataclass
class Config:
    broker: str = "sim"            # sim | kis
    mode: str = "paper"            # paper(모의투자) | real(실전)
    symbols: list[str] = field(default_factory=lambda: ["005930", "000660"])
    interval_sec: int = 60
    dry_run: bool = False          # True면 주문을 보내지 않고 로그만
    holidays: list[str] = field(default_factory=list)  # 휴장일 "YYYY-MM-DD"
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    # 비밀값은 환경변수에서만 읽는다
    app_key: str = ""
    app_secret: str = ""
    account_no: str = ""           # 예: 12345678-01

    @property
    def is_real(self) -> bool:
        return self.mode == "real"


def load_config(path: str | os.PathLike | None = None) -> Config:
    data: dict = {}
    if path and Path(path).exists():
        data = json.loads(Path(path).read_text(encoding="utf-8"))

    cfg = Config(
        broker=data.get("broker", "sim"),
        mode=data.get("mode", "paper"),
        symbols=data.get("symbols", Config().symbols),
        interval_sec=int(data.get("interval_sec", 60)),
        dry_run=bool(data.get("dry_run", False)),
        holidays=list(data.get("holidays", [])),
        strategy=StrategyConfig(**data.get("strategy", {})),
        risk=RiskConfig(**data.get("risk", {})),
    )
    cfg.app_key = os.environ.get("KIS_APP_KEY", "")
    cfg.app_secret = os.environ.get("KIS_APP_SECRET", "")
    cfg.account_no = os.environ.get("KIS_ACCOUNT_NO", "")

    if cfg.mode not in ("paper", "real"):
        raise ValueError("mode는 paper 또는 real 이어야 합니다")
    if cfg.strategy.name == "ma_cross" and cfg.strategy.short_window >= cfg.strategy.long_window:
        raise ValueError("short_window는 long_window보다 작아야 합니다")
    return cfg

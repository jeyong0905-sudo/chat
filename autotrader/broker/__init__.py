from .base import Broker, OrderResult, Position
from .sim import SimBroker


def make_broker(cfg) -> Broker:
    if cfg.broker == "sim":
        return SimBroker()
    if cfg.broker == "kis":
        from .kis import KISBroker
        return KISBroker(cfg.app_key, cfg.app_secret, cfg.account_no, mode=cfg.mode)
    raise ValueError(f"알 수 없는 broker: {cfg.broker}")


__all__ = ["Broker", "OrderResult", "Position", "SimBroker", "make_broker"]

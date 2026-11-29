"""텔레그램 알림. TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID 환경변수가 없으면 아무것도 안 함."""
from __future__ import annotations

import json
import logging
import os
import urllib.request

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, token: str | None = None, chat_id: str | None = None):
        self.token = token if token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.chat_id = chat_id if chat_id is not None else os.environ.get("TELEGRAM_CHAT_ID", "")

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def send(self, text: str) -> None:
        if not self.enabled:
            return
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/sendMessage",
            data=json.dumps({"chat_id": self.chat_id, "text": text}).encode(),
            headers={"content-type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(req, timeout=5).close()
        except Exception as e:  # 알림 실패가 매매를 멈추면 안 됨
            log.warning("텔레그램 전송 실패: %s", e)

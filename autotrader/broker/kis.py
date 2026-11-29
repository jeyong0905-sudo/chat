"""한국투자증권 Open API (국내주식) 브로커.

문서: https://apiportal.koreainvestment.com
- 모의투자 도메인: https://openapivts.koreainvestment.com:29443
- 실전투자 도메인: https://openapi.koreainvestment.com:9443
TR ID는 증권사 정책에 따라 바뀔 수 있으니 API 포털에서 최신값을 확인하세요.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .base import Broker, OrderResult, Position

log = logging.getLogger(__name__)

URLS = {
    "real": "https://openapi.koreainvestment.com:9443",
    "paper": "https://openapivts.koreainvestment.com:29443",
}

# (실전, 모의)
TR = {
    "price": ("FHKST01010100", "FHKST01010100"),
    "daily": ("FHKST01010400", "FHKST01010400"),
    "buy": ("TTTC0012U", "VTTC0012U"),
    "sell": ("TTTC0011U", "VTTC0011U"),
    "balance": ("TTTC8434R", "VTTC8434R"),
}


class KISError(RuntimeError):
    pass


class KISBroker(Broker):
    def __init__(self, app_key: str, app_secret: str, account_no: str,
                 mode: str = "paper", token_cache: str = ".kis_token.json"):
        if not (app_key and app_secret and account_no):
            raise KISError("KIS_APP_KEY, KIS_APP_SECRET, KIS_ACCOUNT_NO 환경변수를 설정하세요")
        if "-" not in account_no:
            raise KISError("계좌번호는 '12345678-01' 형식이어야 합니다")
        self.app_key = app_key
        self.app_secret = app_secret
        self.cano, self.acnt_prdt_cd = account_no.split("-", 1)
        self.mode = mode
        self.base = URLS[mode]
        self.token_cache = Path(token_cache)
        self._token: str | None = None
        self._token_exp = 0.0
        self._last_call = 0.0

    # ---------- 저수준 ----------
    def _tr(self, key: str) -> str:
        real, paper = TR[key]
        return real if self.mode == "real" else paper

    def _throttle(self) -> None:
        # 모의투자는 초당 호출 제한이 빡빡하다(대략 초당 2건)
        gap = 0.55 if self.mode == "paper" else 0.06
        wait = self._last_call + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.time()

    def _http(self, method: str, path: str, headers: dict, params: dict | None = None,
              body: dict | None = None) -> dict:
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        self._throttle()
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            raise KISError(f"HTTP {e.code}: {e.read().decode(errors='replace')}") from e

    def _get_token(self) -> str:
        now = time.time()
        if self._token and now < self._token_exp - 60:
            return self._token
        cache_key = f"{self.mode}:{self.app_key[:6]}"
        if self.token_cache.exists():
            try:
                c = json.loads(self.token_cache.read_text())
                if c.get("key") == cache_key and now < c["exp"] - 60:
                    self._token, self._token_exp = c["token"], c["exp"]
                    return self._token
            except (ValueError, KeyError):
                pass
        # 토큰 발급은 1분에 1회 제한 → 파일에 캐시
        res = self._http("POST", "/oauth2/tokenP", {"content-type": "application/json"},
                         body={"grant_type": "client_credentials",
                               "appkey": self.app_key, "appsecret": self.app_secret})
        if "access_token" not in res:
            raise KISError(f"토큰 발급 실패: {res}")
        self._token = res["access_token"]
        self._token_exp = now + int(res.get("expires_in", 86400))
        self.token_cache.write_text(json.dumps(
            {"key": cache_key, "token": self._token, "exp": self._token_exp}))
        self.token_cache.chmod(0o600)
        return self._token

    def _call(self, method: str, path: str, tr_key: str, params=None, body=None) -> dict:
        headers = {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {self._get_token()}",
            "appkey": self.app_key,
            "appsecret": self.app_secret,
            "tr_id": self._tr(tr_key),
            "custtype": "P",
        }
        res = self._http(method, path, headers, params=params, body=body)
        if res.get("rt_cd") != "0":
            raise KISError(f"[{res.get('msg_cd')}] {res.get('msg1')}")
        return res

    # ---------- Broker 구현 ----------
    def get_price(self, symbol: str) -> float:
        res = self._call("GET", "/uapi/domestic-stock/v1/quotations/inquire-price", "price",
                         params={"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol})
        return float(res["output"]["stck_prpr"])

    def get_daily_closes(self, symbol: str, count: int) -> list[float]:
        # 최근 30영업일까지 반환됨 (최신이 앞)
        res = self._call("GET", "/uapi/domestic-stock/v1/quotations/inquire-daily-price", "daily",
                         params={"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol,
                                 "FID_PERIOD_DIV_CODE": "D", "FID_ORG_ADJ_PRC": "0"})
        rows = [r for r in res.get("output", []) if r.get("stck_clpr")]
        closes = [float(r["stck_clpr"]) for r in reversed(rows)]
        return closes[-count:]

    def _balance(self) -> dict:
        return self._call("GET", "/uapi/domestic-stock/v1/trading/inquire-balance", "balance",
                          params={"CANO": self.cano, "ACNT_PRDT_CD": self.acnt_prdt_cd,
                                  "AFHR_FLPR_YN": "N", "OFL_YN": "", "INQR_DVSN": "02",
                                  "UNPR_DVSN": "01", "FUND_STTL_ICLD_YN": "N",
                                  "FNCG_AMT_AUTO_RDPT_YN": "N", "PRCS_DVSN": "00",
                                  "CTX_AREA_FK100": "", "CTX_AREA_NK100": ""})

    def get_cash(self) -> float:
        out2 = self._balance().get("output2") or [{}]
        # D+2 예수금(결제 반영) 사용
        return float(out2[0].get("prvs_rcdl_excc_amt") or out2[0].get("dnca_tot_amt") or 0)

    def get_positions(self) -> dict[str, Position]:
        positions = {}
        for r in self._balance().get("output1", []):
            qty = int(r.get("hldg_qty", 0))
            if qty > 0:
                positions[r["pdno"]] = Position(r["pdno"], qty, float(r["pchs_avg_pric"]))
        return positions

    def _order(self, side: str, symbol: str, qty: int) -> OrderResult:
        price = self.get_price(symbol)
        try:
            res = self._call("POST", "/uapi/domestic-stock/v1/trading/order-cash", side,
                             body={"CANO": self.cano, "ACNT_PRDT_CD": self.acnt_prdt_cd,
                                   "PDNO": symbol, "ORD_DVSN": "01",  # 01 = 시장가
                                   "ORD_QTY": str(qty), "ORD_UNPR": "0"})
        except KISError as e:
            return OrderResult(False, symbol, side, qty, price, message=str(e))
        odno = (res.get("output") or {}).get("ODNO", "")
        return OrderResult(True, symbol, side, qty, price, order_id=odno, message=res.get("msg1", ""))

    def buy(self, symbol: str, qty: int) -> OrderResult:
        return self._order("buy", symbol, qty)

    def sell(self, symbol: str, qty: int) -> OrderResult:
        return self._order("sell", symbol, qty)

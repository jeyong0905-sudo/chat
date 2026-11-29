# 주식 자동매매 봇 (autotrader)

국내 주식을 정해진 규칙에 따라 자동으로 매수·매도하는 Python 프로그램입니다.
표준 라이브러리만 사용하며(테스트에만 pytest), 한국투자증권 Open API를 지원합니다.

> ⚠️ **투자 손실 책임은 사용자에게 있습니다.** 반드시 `sim` → 모의투자(`paper`) 순서로
> 충분히 검증한 뒤 실전(`real`)을 사용하세요. 백테스트 수익이 미래 수익을 보장하지 않습니다.

## 구성

| 파일 | 역할 |
|---|---|
| `autotrader/strategy.py` | 이동평균 골든/데드 크로스 + RSI 과매수 필터 |
| `autotrader/risk.py` | 손절·익절, 종목당 투자 한도, 일일 손실·주문 횟수 제한 |
| `autotrader/engine.py` | 장 시간(평일 09:00~15:20 KST) 동안 주기적으로 신호 확인 → 주문, `trades.csv` 기록 |
| `autotrader/broker/sim.py` | API 키 없이 돌려보는 가상 브로커 |
| `autotrader/broker/kis.py` | 한국투자증권 REST API (시세, 잔고, 시장가 주문) |
| `autotrader/backtest.py` | 과거 일봉 CSV로 전략 검증 |

## 빠른 시작

```bash
cp config.example.json config.json

# 1) 백테스트 (합성 데이터 또는 date,close CSV)
python -m autotrader backtest
python -m autotrader backtest --csv samsung.csv

# 2) 가상 브로커로 실행 (장 시간 무시, 빠르게 50회)
python -m autotrader run --ignore-hours --interval 0 --steps 50
```

## 한국투자증권 모의투자 연결

1. [KIS Developers](https://apiportal.koreainvestment.com)에서 모의투자 계좌 신청 후 App Key/Secret 발급
2. 환경변수 설정 (비밀값은 config 파일에 넣지 마세요)
   ```bash
   export KIS_APP_KEY=...
   export KIS_APP_SECRET=...
   export KIS_ACCOUNT_NO=12345678-01
   ```
3. `config.json`에서 `"broker": "kis"`, `"mode": "paper"`
4. 처음엔 `"dry_run": true`로 주문 없이 신호만 확인 → 이후 `false`
   ```bash
   python -m autotrader balance
   python -m autotrader run
   ```

실전은 `"mode": "real"` + 실행 시 `--i-understand-real-money` 플래그가 필요합니다.

## 텔레그램 알림 (선택)

매수·매도 체결, 주문 실패, 오류 중단 시 텔레그램으로 알려줍니다.

1. 텔레그램에서 `@BotFather` → `/newbot` 으로 봇 만들고 토큰 받기
2. 만든 봇에게 아무 메시지나 보낸 뒤 `https://api.telegram.org/bot<토큰>/getUpdates` 에서 `chat.id` 확인
3. 환경변수 설정
   ```bash
   export TELEGRAM_BOT_TOKEN=...
   export TELEGRAM_CHAT_ID=...
   ```

설정하지 않으면 알림 없이 그대로 동작합니다.

## 설정 (`config.json`)

- `symbols`: 종목코드 6자리 목록
- `holidays`: 휴장일 목록(`"YYYY-MM-DD"`). 주말은 자동 제외. 매년 KRX 휴장일을 추가하세요
- `interval_sec`: 확인 주기(초). 모의투자는 API 호출 제한이 있어 60초 이상 권장
- `strategy.short_window` / `long_window`: 단기/장기 이동평균 일수
- `strategy.rsi_overbought`: RSI가 이 값 이상이면 매수 신호 무시
- `risk.max_position_krw`: 종목당 최대 투자금
- `risk.stop_loss_pct` / `take_profit_pct`: 평단 대비 손절/익절 비율
- `risk.daily_loss_limit_krw`: 당일 실현손실이 이만큼 나면 매수 중단
- `risk.max_orders_per_day`: 하루 최대 주문 수

## 알아둘 점

- 공휴일은 `holidays`에 직접 넣어야 합니다. 예시 파일에는 2026년 남은 휴장일만 있으니 2027년 것을 추가하세요.
- 주문은 시장가이며, 체결 여부는 별도로 조회하지 않습니다. 기록된 가격은 주문 직전 현재가입니다.
- KIS TR ID(`broker/kis.py`의 `TR`)는 증권사 정책으로 바뀔 수 있으니 API 포털에서 확인하세요.
- 전략을 바꾸려면 `strategy.py`에 `signal(closes) -> Signal` 메서드를 가진 클래스를 만들면 됩니다.

## 테스트

```bash
python -m pytest
```

# 주식 자동매매 봇 (autotrader)

국내 주식을 정해진 규칙에 따라 자동으로 매수·매도하는 Python 프로그램입니다.
표준 라이브러리만 사용하며(테스트에만 pytest), 한국투자증권 Open API를 지원합니다.

> ⚠️ **투자 손실 책임은 사용자에게 있습니다.** 반드시 `sim` → 모의투자(`paper`) 순서로
> 충분히 검증한 뒤 실전(`real`)을 사용하세요. 백테스트 수익이 미래 수익을 보장하지 않습니다.

## 구성

| 파일 | 역할 |
|---|---|
| `autotrader/strategy.py` | 전략 3종: 이동평균 크로스, 볼린저밴드, 변동성 돌파 |
| `autotrader/risk.py` | 손절·익절, 종목당 투자 한도, 일일 손실·주문 횟수 제한 |
| `autotrader/engine.py` | 장 시간(평일 09:00~15:20 KST) 동안 주기적으로 신호 확인 → 주문, `trades.csv` 기록 |
| `autotrader/broker/sim.py` | API 키 없이 돌려보는 가상 브로커 |
| `autotrader/broker/kis.py` | 한국투자증권 REST API (시세, 잔고, 시장가 주문) |
| `autotrader/backtest.py` | 과거 일봉 CSV로 전략 검증·비교 |
| `autotrader/dashboard.py` | 웹 대시보드 (자산 추이, 보유 종목, 신호, 주문 내역, 매수 중지 버튼) |

## 빠른 시작

```bash
cp config.example.json config.json

# 1) 실제 과거 데이터(네이버 금융, 약 3년치) 받아서 전략 3개 비교
python -m autotrader fetch 005930 000660 035420 --days 750
python -m autotrader backtest --compare --csv data/*.csv

# 2) 가상 브로커로 실행 + 대시보드 (브라우저에서 http://127.0.0.1:8000)
python -m autotrader run --ignore-hours --interval 1 --steps 300 --dashboard 8000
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

## 전략

`config.json`의 `strategy.name` 또는 `--strategy` 옵션으로 고릅니다.

| 이름 | 매수 | 매도 | 설정값 |
|---|---|---|---|
| `ma_cross` | 단기 이평이 장기 이평을 상향 돌파 (RSI 과매수면 무시) | 하향 돌파 | `short_window`, `long_window`, `rsi_period`, `rsi_overbought` |
| `bollinger` | 하단 밴드 아래로 빠졌다가 다시 올라올 때 | 상단 밴드 도달 | `bb_period`, `bb_k` |
| `breakout` | 오늘 시가 + `k` × 전일(고가−저가) 돌파 시, 종목당 하루 1회 | 15:10 이후 전량 청산 | `breakout_k` |

모든 전략에 손절·익절·일일 손실 한도가 공통으로 적용됩니다.
`breakout`은 15:10에 `symbols`에 있는 종목을 **전부** 팔기 때문에, 직접 장기 보유 중인 종목은 `symbols`에 넣지 마세요.

## 백테스트 결과 읽는 법

```
[bollinger] 투입금 대비 +51.37% (단순보유 -20.96%) | 전체 계좌 +5.14% | 매도 18회, 승률 56% | 최대낙폭 1.86%
```

- **투입금 대비**: 한 번에 `max_position_krw`(기본 100만 원)만 투자하므로, 그 금액 기준 수익률. 단순보유와 비교할 때 이 값을 보세요.
  매번 같은 금액을 다시 채워 넣기 때문에 손실이 -100%를 넘을 수도 있습니다.
- **전체 계좌**: 1,000만 원 계좌 전체 기준 수익률.
- 수수료 0.015%와 매도 시 거래세 0.18%를 반영합니다. 시장가 주문에서 생기는 슬리피지는 반영하지 않으므로 실제로는 더 나쁠 수 있습니다.

## 자동 학습 (이익이면 + 점수, 손실이면 − 점수)

```bash
python -m autotrader optimize --csv data/*.csv --trials 300
python -m autotrader optimize --csv data/*.csv --save   # 1등 설정을 config.json에 저장
```

과거 데이터로 수백 가지 설정(전략 종류, 이평 기간, 밴드 폭, 손절·익절 비율 등)을 시험 매매해 보고,
**번 돈만큼 + 점수, 잃은 돈만큼 − 점수**를 매겨 점수가 가장 높은 설정을 찾습니다.

과거에만 잘 맞는 "벼락치기 암기"를 막기 위해:

- 데이터를 **학습 구간(앞 70%)**과 **시험 구간(뒤 30%)**으로 나눠, 설정은 학습 점수로만 고르고 처음 보는 시험 구간으로 채점합니다.
- 학습 구간 거래가 종목당 3회 미만인 설정은 버립니다(몇 번의 운 좋은 거래로 1등이 되는 것 방지).
- `--save`는 1등 설정의 시험 점수가 **플러스이면서 현재 설정보다 좋을 때만** 저장합니다.

학습은 과거 데이터로만 하며, 실제 매매 중에 설정을 스스로 바꾸지는 않습니다.
새 데이터로 다시 배우려면 주기적으로(예: 한 달에 한 번) `fetch` → `optimize`를 다시 실행하세요.

## 손익 표시

매도할 때마다 수수료·세금을 뺀 손익을 **이익은 +, 손실은 −** 로 보여줍니다.

- 로그·텔레그램: `[매도] 005930 5주 @ 71,000원 (손절 -5.2%) | 손익 -19,250원 (-5.14%) 손실 | 오늘 누적 -19,250원`
- 대시보드: 이익은 빨간 `+`, 손실은 파란 `−`
- `trades.csv`의 `pnl` 열 (예전 형식 파일은 `trades.old.csv`로 옮겨 둠)

## 체결 확인

주문 후 최대 10초 동안 체결 내역을 조회해 실제 체결 수량과 평균 체결가를 기록합니다.

- `filled`(체결) / `partial`(부분체결) / `unfilled`(미체결) / `rejected`(주문 거부)로 `trades.csv`에 남음
- 부분체결·미체결이면 로그와 텔레그램으로 경고 → HTS/MTS에서 직접 확인하세요
- 실현손익은 실제로 체결된 수량·가격으로만 계산

## 웹 대시보드

`run`에 `--dashboard 8000`을 붙이면 http://127.0.0.1:8000 에서 볼 수 있습니다.
화면은 5초마다 갱신되며, 엔진이 만든 최신 상태를 보여주기만 하므로 새로고침해도 증권사 API를 추가로 호출하지 않습니다.

- 총 평가자산, 현금, 평가손익, 오늘 실현손익, 주문 횟수
- 평가자산 추이 차트, 보유 종목, 종목별 신호와 지표, 최근 주문(체결 상태 포함)
- **신규 매수 중지/재개 버튼**: 중지해도 손절·익절·청산 매도는 계속 실행

기본은 이 컴퓨터에서만 접속됩니다. 휴대폰 등 다른 기기에서 보려면:

```bash
export AUTOTRADER_DASHBOARD_TOKEN=아무도-모를-긴-문자열
python -m autotrader run --dashboard 8000 --dashboard-host 0.0.0.0
# 접속: http://<PC의 IP>:8000/?token=아무도-모를-긴-문자열
```

토큰 없이 외부 공개는 거부됩니다. 계좌 정보가 보이는 화면이니 공유기 포트포워딩 등으로 인터넷에 직접 노출하지 마세요(HTTPS가 아님).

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
- 주문은 시장가입니다. 체결 조회 시간(10초)을 넘긴 주문은 취소하지 않고 그대로 둡니다.
- KIS TR ID(`broker/kis.py`의 `TR`)는 증권사 정책으로 바뀔 수 있으니 API 포털에서 확인하세요.
- 새 전략은 `strategy.py`에서 `Strategy`를 상속해 `signal(bars) -> Signal`을 구현하고 `STRATEGIES`에 등록하면 됩니다.
- 변동성 돌파 백테스트는 일봉만으로 계산하므로, 같은 날 목표가와 손절가를 둘 다 건드리면 손절이 먼저 났다고 보수적으로 가정합니다.

## 테스트

```bash
python -m pytest
```

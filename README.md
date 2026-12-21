# 📈 관심종목 카카오톡 알림

GitHub Actions로 **무료**로 돌아가는 개인용 주식 알림입니다. PC를 켜둘 필요가 없습니다.

| 기능 | 언제 | 내용 |
|---|---|---|
| 🇰🇷 아침 국내 브리핑 | 평일 08:00 전후 | 코스피·코스닥·환율·전날 미국 지수 + 관심종목 시세·지표 + 종목별 뉴스 |
| 🇺🇸 저녁 해외 브리핑 | 평일 22:00 전후 | S&P500·나스닥·선물·VIX·금리·달러 + 관심종목 시세·프리마켓 + 뉴스 |
| 🚀🚨 급등락 알림 | 장중 5~15분마다 | ±3/5/7/10% 단계 돌파, 거래량 급증, 52주 신고가/신저가, 목표가 도달 (관련 뉴스 첨부) |
| 🚨 긴급 알림 | 장중, 밤에도 | ±5% 이상이면 가장 높은 우선순위로 울리고, 왜 움직였는지 정리한 **원인 리포트**를 함께 보냄 |
| 📰 새 소식 알림 | 장중·장 전후 | 중요 키워드가 들어간 새 기사, 📢 DART/SEC 공시 |
| 🌙 방해 금지 | 01:00~07:00 | ±5% 이상(긴급)만 알림, 뉴스는 보류했다가 07시 이후 전송 |

- 뉴스는 카톡에 **제목 + 출처**만 보이고, 누르면 원문 기사가 열립니다.
- "전체 리포트 보기"를 누르면 지표·뉴스가 정리된 웹 페이지(GitHub Pages)가 열립니다.
- 상승은 빨강, 하락은 파랑(국내 표기 방식)입니다.

---

## 처음 설정 (약 20~30분, 한 번만)

### 1. 관심종목 정하기 (비공개)
관심종목은 [stocks.yaml](stocks.yaml)에 적습니다. 이 파일은 GitHub에 올라가지 않고 **Secret `STOCKS_YAML`** 로만 저장되어 다른 사람이 볼 수 없습니다.
종목을 바꾼 뒤에는 이 명령으로 Secret을 갱신하세요:

```powershell
gh secret set STOCKS_YAML --repo 내아이디/stock-alert --body (Get-Content stocks.yaml -Raw -Encoding utf8)
```

알림 단계·키워드·방해 금지 시간 같은 공개 설정은 [config.yaml](config.yaml)에서 바꿉니다.

**종목이 드러나지 않게 처리된 부분**
- 저장소에는 종목 목록이 없습니다 (Secret에만 있음).
- 공개되는 Actions 실행 로그에서는 종목명·코드·티커가 `***` 로 가려집니다.
- 리포트 페이지는 **암호화**되어 올라갑니다. 복호화 키(Secret `REPORT_KEY`)는 카톡 링크의 `#` 뒤에만 들어 있어서, 카톡 링크로 열 때만 내용이 보입니다.

### 2. GitHub 저장소 만들기
1. https://github.com 가입/로그인 → 오른쪽 위 **+** → **New repository**
2. 이름: `stock-alert`, **Public** 선택 (Public이어야 Actions가 무제한 무료) → Create
3. 이 폴더에서 아래 명령 실행 (`내아이디`를 본인 GitHub 아이디로):

```powershell
git add -A
git commit -m "관심종목 알림"
git remote add origin https://github.com/내아이디/stock-alert.git
git push -u origin main
```

> 키·토큰은 코드에 넣지 않고 GitHub Secrets에만 넣기 때문에 Public이어도 노출되지 않습니다.

### 3. 카카오 앱 만들기 (Kakao Developers)
1. https://developers.kakao.com 로그인 → **내 애플리케이션** → **애플리케이션 추가하기** (이름 예: 주식알림)
2. **앱 키**에서 **REST API 키** 복사해 두기
3. **플랫폼 → Web → 사이트 도메인**에 `https://내아이디.github.io` 등록
   (모든 링크가 이 도메인을 거쳐 열리게 만들어 두었기 때문에 이것 하나만 등록하면 됩니다)
4. **카카오 로그인** → 활성화 **ON**, **Redirect URI**에 `http://localhost:8080/callback` 등록
5. **카카오 로그인 → 동의항목** → **카카오톡 메시지 전송(talk_message)** 을 "선택 동의"로 설정
6. (보안 → Client Secret을 켰다면 그 값도 복사)

### 4. 카카오 토큰 발급
PC에 파이썬이 있으면 이 폴더에서:

```powershell
python setup_kakao.py
```

REST API 키를 입력하면 브라우저가 열립니다. 카카오 로그인 후 동의하면 토큰이 발급되고, 카톡 **나와의 채팅**으로 테스트 메시지가 옵니다.
마지막에 나오는 값을 다음 단계에서 Secret으로 등록합니다. (GitHub CLI `gh`가 설치돼 있으면 자동 등록도 됩니다)

### 5. GitHub Secrets 등록
저장소 → **Settings → Secrets and variables → Actions → New repository secret**

| 이름 | 필수 | 어디서 |
|---|---|---|
| `STOCKS_YAML` | ✅ | stocks.yaml 내용 (1단계 명령) |
| `REPORT_KEY` | ✅ | 리포트 암호화 키. 아래 명령으로 생성 |
| `KAKAO_REST_API_KEY` | ✅ | 3단계 REST API 키 |
| `KAKAO_REFRESH_TOKEN` | ✅ | 4단계 결과 |
| `KAKAO_CLIENT_SECRET` | Client Secret을 켰을 때만 | 3단계 |
| `GH_PAT` | 권장 | 아래 '토큰 자동 갱신' 참고 |
| `NAVER_CLIENT_ID` / `NAVER_CLIENT_SECRET` | 선택 (예비용) | https://developers.naver.com → 애플리케이션 등록 → **검색** API 선택 |
| `DART_API_KEY` | 선택 (국내 공시 알림) | https://opendart.fss.or.kr → 인증키 신청 (무료) |
| `SEC_USER_AGENT` | 선택 (미국 공시 알림) | `이름 이메일주소` 형식 문자열 (SEC 규정상 연락처 필요) |
| `ANTHROPIC_API_KEY` | 선택·유료 (AI 한 줄 요약) | https://console.anthropic.com |

`REPORT_KEY` 생성·등록:

```powershell
gh secret set REPORT_KEY --repo 내아이디/stock-alert --body (python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip('='))")
```

> 국내 종목 뉴스는 키 없이 **네이버 증권 종목 뉴스**에서 가져옵니다. 네이버 검색 API 키는 그게 실패했을 때의 예비용이라 없어도 됩니다. 선택 항목은 없어도 나머지 기능은 모두 작동합니다.

**토큰 자동 갱신 (`GH_PAT`, 권장)**
카카오 리프레시 토큰은 약 2개월마다 바뀝니다. 이 토큰을 넣어두면 새 토큰을 자동으로 Secret에 저장합니다.
1. GitHub → 프로필 → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**
2. Repository access: **Only select repositories → stock-alert**
3. Permissions → Repository permissions → **Secrets: Read and write**
4. 만료 기간은 원하는 만큼(최대 1년) → 생성된 토큰을 `GH_PAT` Secret으로 등록

`GH_PAT`가 없으면 토큰 만료 한 달 전부터 카톡으로 "토큰 갱신 필요" 알림이 하루 한 번 옵니다. 그때 4단계를 다시 하면 됩니다.

### 6. 실행 확인
1. 저장소 **Actions** 탭 → (처음이면) 워크플로 사용 허용
2. **report** → **Run workflow** → `kr` 선택 → 실행 → 카톡으로 아침 브리핑이 오는지 확인
3. **Settings → Pages** → Source: **Deploy from a branch**, Branch: **gh-pages** / **(root)** → Save
   (1~2분 뒤부터 "전체 리포트 보기" 버튼이 작동합니다)
4. **watch** → **Run workflow** (force 체크) → 첫 실행은 기존 뉴스를 '이미 본 것'으로 표시만 하고, 그 뒤부터 새 소식만 알립니다.

이제 끝입니다. 이후로는 자동으로 돌아갑니다. 🎉

---

## 알림 예시

```
🇰🇷 12/02(수) 아침 국내 브리핑

코스피 5,284.58 ▲2.44%
코스닥 731.72 ▼0.24%
원/달러 1,327.49 ▲0.18%

카카오 41,800 ▲1.62%
NAVER 215,000 ▲3.96%
        [ 전체 리포트 보기 ]
```
```
🚀 [급등] NAVER ▲5.12% · 226,000
· 전일 대비 +5% 돌파
· 거래량 평소(20일 평균)의 3.2배
💡 AI 신사업 발표 보도가 이어지며 상승한 것으로 보임   ← AI 요약(선택)
        [ 시세 보기 ]
```
```
📰 [새 소식] 카카오
 • 카카오, ○○와 AI 공급계약 체결          연합뉴스
 • 카카오 4분기 영업이익 전망 상향          한국경제
        (누르면 원문 기사)
```

---

## 자주 묻는 것

**알림이 몇 분씩 늦어요.** GitHub Actions의 예약 실행은 무료라서 5~15분 정도 늦을 수 있습니다. 더 빨라야 하면 상시 서버(Oracle Cloud 무료 서버 등)로 옮기면 됩니다. 코드는 그대로 쓰고 `python -m stockalert watch`를 1분마다 실행하면 됩니다.

**알림 시간을 바꾸고 싶어요.** [.github/workflows/report.yml](.github/workflows/report.yml)의 `cron`을 고치세요. **UTC 기준**이라 한국시간에서 9시간을 빼야 합니다. (예: 한국 07:50 → `50 22 * * 0-4`, 전날 22시)

**알림이 너무 많아요/적어요.** [config.yaml](config.yaml)에서
- `price_alert.levels`: 단계를 `[5, 10]`처럼 줄이기
- `news_alert.mode`: `keywords` (중요 기사만) ↔ `all` (종목명 들어간 기사 전부)
- `news_alert.daily_limit_per_stock`: 종목당 하루 뉴스 알림 수
- `report.kakao_news_min_change`: 리포트에서 뉴스 메시지를 보낼 최소 등락률

**휴장일에는?** 시세가 변하지 않아 급등락 알림은 오지 않습니다. 정기 리포트는 마지막 거래일 기준으로 옵니다.

**토큰 다시 발급.** `python setup_kakao.py`를 다시 실행하고 `KAKAO_REFRESH_TOKEN` Secret을 새 값으로 바꾸면 됩니다.

**내 PC에서 미리보기.** 카톡을 보내지 않고 화면에만 출력합니다:

```powershell
pip install -r requirements.txt
```
```powershell
python -m stockalert report kr --dry-run
```
```powershell
python -m stockalert watch --force --dry-run
```

---

## 구성

```
stocks.yaml              ← 관심종목 (비공개, Git에 안 올라감)
config.yaml              ← 알림 조건 (공개)
setup_kakao.py           ← 카카오 토큰 처음 발급
stockalert/
  market.py              ← 시세·지표 (네이버 증권, Yahoo Finance)
  news.py                ← 뉴스(네이버/Google/Yahoo)·공시(DART/SEC)·필터
  kakao.py               ← 카톡 전송, 토큰 갱신
  report.py              ← 아침·저녁 리포트 + 웹 리포트 페이지
  watch.py               ← 급등락·새 소식 감시
  urgent.py              ← ±5% 긴급 알림 + 원인 리포트
  ai.py                  ← (선택) AI 한 줄 요약
.github/workflows/
  report.yml             ← 아침·저녁 리포트 스케줄
  watch.yml              ← 5분 간격 감시
```

- 시세 데이터는 네이버 증권·Yahoo Finance의 공개 데이터를 씁니다. 비공식 경로라 사이트가 바뀌면 코드 수정이 필요할 수 있습니다.
- 이 알림은 정보 제공용이며 투자 판단의 책임은 본인에게 있습니다.

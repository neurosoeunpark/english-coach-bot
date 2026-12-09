# English Coach Bot 🎯

영어 회화 수업을 위한 Discord 봇입니다. 비용은 $0이에요.

| 시각 (KST) | 모드 | 보내는 것 |
|---|---|---|
| 월~금 18:40 | `prep` | 🎯 오늘의 구동사 치트시트 |
| 화~토 08:00 | `morning` | 🌅 복습 카드 + 📰 오늘의 아티클 3선 (봇이 쓴 매거진 기사 PDF, 각각 별도 메시지) |

정확한 시각에 실행되도록 **cron-job.org**가 GitHub Actions를 호출합니다. GitHub 자체 예약은 몇 시간씩 밀릴 수 있어서 쓰지 않아요.

```
english-coach-bot/
├── .github/workflows/daily_prep.yml   # 실행 정의 (수동·외부 호출 전용)
├── scripts/send_cheat_sheet.py        # 메인 (모드별 실행, LLM, Discord 발송)
├── scripts/articles.py                # 소재 기사 수집·가중치 선택
├── scripts/journal.py                 # 저널 스타일 PDF·미리보기 렌더링 (헤드리스 Chrome)
├── assets/fonts/                      # Playfair Display, Source Serif 4 (OFL)
├── data/history.json                  # 보낸 구동사 기록
├── data/articles_history.json         # 보낸 기사 기록 (중복 방지)
└── requirements.txt
```

---

## 오늘의 아티클

- 아래 10개 소스에서 가중치에 따라 **서로 다른 소스의 소재 3개**를 고르고, 기사 3편을 씁니다. 3편은 섹션(Technology, Culture 등)이 겹치지 않게 쓰고, 겹치면 다시 씁니다. 하루가 1호이고 기사는 A·B·C로 구분해요(`No. 3-A`). 하나가 실패해도 나머지는 발송됩니다.

  | 키 | 소스 | 기본 가중치 |
  |---|---|---|
  | `conversation` | The Conversation (전문가 해설) | 0.15 |
  | `npr` | NPR (기술·과학·건강·문화·음식 분야) | 0.15 |
  | `ted` | TED (강연 소개글) | 0.12 |
  | `restofworld` | Rest of World (세계 테크) | 0.1 |
  | `koreaherald` | The Korea Herald | 0.1 |
  | `sciencedaily` | ScienceDaily | 0.1 |
  | `sedaily` | 서울경제 영문판 | 0.08 |
  | `psyche` | Psyche (심리 에세이) | 0.08 |
  | `bbc` | BBC News (기술·과학·문화·건강 분야) | 0.07 |
  | `bbckorea` | BBC 코리아 (한국어 기사 → 영어로 작성) | 0.05 |

  **무거운 주제 거르기:** 정치·전쟁·사건사고·재판 같은 주제는 제목·요약의 키워드로 걸러서 소재로 쓰지 않아요. 기준은 `scripts/articles.py`의 `HEAVY_EN`, `HEAVY_KO` 목록이에요. 글의 톤도 "커피 마시며 얘기할 만한 가벼운 주제"로 쓰도록 지시합니다.

  RSS 소스를 더 넣으려면 `scripts/articles.py`의 `RSS_SOURCES`에 한 줄 추가하고 `ARTICLE_WEIGHTS`에 키를 넣으면 됩니다.
- LLM(Gemini → Groq 폴백)이 소재를 바탕으로 **B1-B2 수준, 250-350단어의 매거진 기사**를 새로 씁니다. 섹션명, 부제, 인용구도 함께 씁니다. 원문 문장은 베끼지 않고, 사실은 원문에 있는 것만 씁니다.
- 결과는 **해외 매거진 스타일 PDF 2페이지**로 만들어 보냅니다.
  - 1페이지: 제호 *The Morning Reader*, 헤드라인, 2단 본문, 드롭캡, 인용구
  - 2페이지: 단어장 10개(왼쪽 단어·연어·숙어 5, 오른쪽 구동사 5, 영영 뜻 + 예문), 토론 질문 5개
- 페이지가 꽉 차도록 글자 크기와 문단 간격이 기사 길이에 맞춰 자동 조절됩니다. 레벨 표시(B1–B2)는 프롬프트의 목표 수준을 적은 고정값입니다.
- Discord에는 1페이지 미리보기 이미지와 vocab 한국어 뜻이 함께 표시됩니다.
- **TED 소재:** 강연 페이지의 제목, 연사, 행사, 설명(2~3문장)만 씁니다. 강연 대본(스크립트)은 쓰지 않아요. 그래서 TED 기사는 "이 강연이 다루는 아이디어"를 소개하는 글이 되고, 연사가 하지 않은 말은 지어내지 않도록 했습니다.
- 한 번 쓴 소재는 `articles_history.json`에 기록돼서 다시 나오지 않아요.
- 카드에 반응(이모지)을 달고 `translate` 모드를 실행하면, 튜터에게 붙여넣을 복사용 텍스트를 보냅니다.
- **로컬 미리보기:** `DRY_RUN=1 python scripts/send_cheat_sheet.py --mode articles`를 실행하면 `out/` 폴더에 PDF가 저장됩니다(Chrome 또는 Edge 필요).

**소스 점검:** Actions → Run workflow → `sources`로 실행하면, 각 사이트에서 기사를 몇 개 찾았는지 로그로만 보여줍니다. 발송은 하지 않아요. 사이트 구조가 바뀌어 기사가 안 잡힐 때 이걸로 확인하세요.

---

## 설정값

**Secrets** (Settings → Secrets and variables → Actions → Secrets)

| 이름 | 용도 |
|---|---|
| `DISCORD_WEBHOOK_URL` | 필수 — 발송 채널 |
| `GEMINI_API_KEY` | 필수 (Groq만 쓸 경우 생략 가능) |
| `GROQ_API_KEY` | 권장 — Gemini 실패 시 폴백 |
| `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID` | 선택 — 복습 카드에 튜터 피드백 반영 |

**Variables** (같은 화면의 Variables 탭, 모두 선택)

| 이름 | 기본값 | 설명 |
|---|---|---|
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | 모델이 단종되면 여기서 변경 |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | |
| `LLM_ORDER` | `gemini,groq` | Gemini가 자주 붐비면 `groq,gemini`로 바꿔 Groq를 먼저 시도 |
| `ARTICLE_WEIGHTS` | 위 표 참고 | 소재 소스 가중치 (예전에 engoo를 넣어 두었어도 자동으로 무시됨) |
| `CLASS_TIME` | `19:20` | 치트시트 제목에 표시되는 수업 시각 |
| `LLM_TIME_BUDGET` | `720` | LLM이 실패하면 성공할 때까지 다시 시도하는 최대 시간(초). 서버 혼잡이나 규칙 위반 시 Gemini·Groq을 번갈아 계속 시도 |
| `ARTICLE_COUNT` | `3` | 아침마다 보낼 아티클 수 |
| `ISSUE_START` | `2026-12-08` | 이 날짜부터 보낸 아티클로 PDF의 No. 번호를 셉니다. 바꾸면 그날 첫 발송이 No. 1 |

**Settings → Actions → General → Workflow permissions**는 **Read and write**로 설정해야 합니다.

---

## cron-job.org 설정

### 1. GitHub 토큰 발급
1. GitHub 오른쪽 위 프로필 → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**으로 이동합니다.
2. Token name은 `cron-job`, Expiration은 원하는 기간으로 정합니다. 만료일은 캘린더에 적어두세요. 만료되면 실행이 멈춥니다.
3. Repository access는 **Only select repositories → english-coach-bot**을 선택합니다.
4. Permissions → Repository permissions에서 **Actions**를 **Read and write**로 설정합니다.
5. **Generate token**을 누르고 토큰(`github_pat_...`)을 복사합니다.

### 2. cron-job.org 작업 두 개 만들기
1. cron-job.org에 가입하고, 계정 설정에서 시간대를 **Asia/Seoul**로 맞춥니다.
2. **CREATE CRONJOB**을 누르고 아래처럼 입력합니다.

| 항목 | 치트시트 작업 | 아침 작업 |
|---|---|---|
| Title | `English prep` | `English morning` |
| URL | (아래 URL, 두 작업 공통) | 같음 |
| Schedule | Custom: 월~금, 18시 40분 | Custom: 화~토, 8시 0분 |
| Request body | `{"ref":"main","inputs":{"mode":"prep"}}` | `{"ref":"main","inputs":{"mode":"morning"}}` |

URL:
```
https://api.github.com/repos/neurosoeunpark/english-coach-bot/actions/workflows/daily_prep.yml/dispatches
```

**ADVANCED** 탭에서는 두 작업 모두 똑같이 설정합니다.
- Request method: **POST**
- Headers 4개:
  - `Accept`: `application/vnd.github+json`
  - `Authorization`: `Bearer 여기에_토큰`
  - `X-GitHub-Api-Version`: `2022-11-28`
  - `Content-Type`: `application/json`

3. 저장 후 **TEST RUN**을 눌러 응답 코드가 **204**면 성공입니다. GitHub Actions 탭에 실행이 하나 생겨요.

| 응답 코드 | 의미 |
|---|---|
| 204 | 정상 |
| 401 | 토큰이 틀렸거나 만료됨 |
| 403 | 토큰에 Actions 쓰기 권한이 없음 |
| 404 | URL 오타 또는 토큰이 이 레포에 접근할 수 없음 |
| 422 | body 형식 오류 (`ref`나 `mode` 값 확인) |

---

## 운영 메모

- **실패 알림:** LLM이나 기사 수집이 실패하면 채널에 ⚠️ 알림이 옵니다. `morning`은 복습 카드와 아티클 중 하나가 실패해도 나머지는 발송돼요.
- **공휴일에도 발송됩니다.** 쉬고 싶은 날은 cron-job.org에서 작업을 잠시 끄세요.
- **피드백은 채널에 직접 붙여넣어야 합니다.** 스레드에 붙여넣으면 봇이 읽지 못해요.

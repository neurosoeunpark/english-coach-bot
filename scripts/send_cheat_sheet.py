#!/usr/bin/env python3
"""
English Coach Bot — Discord 구동사 치트시트 & 아침 복습 카드

사용법:
  --mode prep      수업 전 치트시트 (18:40 KST)
  --mode review    아침 복습 카드
  --mode articles  오늘의 아티클 (소스 기사를 바탕으로 LLM이 매거진 기사 작성 → 저널 스타일 PDF 발송)
  --mode morning   review + articles (각각 별도 메시지, 08:00 KST)
  --mode sources   기사 소스 점검만 (발송 없음)
  --mode translate 반응(이모지)이 달린 아티클 카드의 복사용 텍스트 발송

환경 변수:
  필수  DISCORD_WEBHOOK_URL
  필수  GEMINI_API_KEY 또는 GROQ_API_KEY (둘 다 있으면 Gemini 우선, 실패 시 Groq 폴백)
  선택  DISCORD_BOT_TOKEN, DISCORD_CHANNEL_ID  → 복습 시 채널의 튜터 피드백을 읽음
  선택  GEMINI_MODEL (기본 gemini-3.5-flash-lite), GROQ_MODEL (기본 openai/gpt-oss-120b)
  선택  LLM_ORDER (기본 gemini,groq — 먼저 시도할 순서)
  선택  ARTICLE_WEIGHTS (기본: 소스 9개, README 참고), CHROME_PATH (PDF 렌더링용, 보통 자동)
  선택  CLASS_TIME (기본 19:20), DRY_RUN=1 (Discord 발송·히스토리 저장 없이 출력만, PDF는 out/에 저장)
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

import articles as art
import journal

# ───────────────────────── 설정 ─────────────────────────
KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
HISTORY_PATH = ROOT / "data" / "history.json"
ARTICLES_HISTORY_PATH = ROOT / "data" / "articles_history.json"
HISTORY_KEEP = 60          # 보관할 수업 기록 수
AVOID_LOOKBACK = 20        # 최근 N회 수업의 표현은 재출제 금지
FEEDBACK_MAX_CHARS = 8000  # LLM에 넘길 피드백 최대 길이


def env(name: str, default: str = "") -> str:
    # GitHub Actions에서 미설정 secret은 빈 문자열로 들어오므로 `or default` 처리
    return (os.getenv(name) or default).strip()


GEMINI_API_KEY = env("GEMINI_API_KEY")
GEMINI_MODEL = env("GEMINI_MODEL", "gemini-3.5-flash-lite")
GROQ_API_KEY = env("GROQ_API_KEY")
GROQ_MODEL = env("GROQ_MODEL", "openai/gpt-oss-120b")
LLM_ORDER = [x.strip().lower() for x in env("LLM_ORDER", "gemini,groq").split(",") if x.strip()]
DISCORD_WEBHOOK_URL = env("DISCORD_WEBHOOK_URL")
DISCORD_BOT_TOKEN = env("DISCORD_BOT_TOKEN")
DISCORD_CHANNEL_ID = env("DISCORD_CHANNEL_ID")
CLASS_TIME = env("CLASS_TIME", "19:20")
DRY_RUN = env("DRY_RUN") == "1"
LLM_TIME_BUDGET = int(env("LLM_TIME_BUDGET", "720"))   # 성공할 때까지 LLM을 다시 시도하는 최대 시간(초)
LLM_ROUND_PAUSE = 30                                    # 한 바퀴 실패 후 쉬는 시간(초)
ARTICLE_WEIGHTS = art.parse_weights(env("ARTICLE_WEIGHTS", "engoo:0.15,conversation:0.15,npr:0.15,ted:0.12,restofworld:0.1,koreaherald:0.1,sciencedaily:0.1,sedaily:0.08,psyche:0.08,bbc:0.07,bbckorea:0.05"))

RETRYABLE = {429, 500, 502, 503, 504}
WEEKDAYS_KO = ["월", "화", "수", "목", "금", "토", "일"]
THEMES = [
    "work & meetings", "daily routine", "plans & schedules", "feelings & reactions",
    "problems & solutions", "socializing & small talk", "health & energy",
    "money & shopping", "learning & self-improvement", "commuting & travel",
]

# ───────────────────────── 프롬프트 ─────────────────────────
PREP_SYSTEM = """You are an expert English conversation coach for Korean speakers.
Generate 2 practical, conversational phrasal verbs for an upcoming 30-minute 1:1 online English conversation class.

Target level: B1 to B2 (Intermediate).
Criteria:
- Choose phrasal verbs that native speakers use frequently in daily life or work, but Korean learners usually replace with a single generic verb (e.g. 'call off' instead of 'cancel', 'put off' instead of 'postpone', 'wrap up' instead of 'finish').
- The learner understands them when reading or listening but rarely uses them when speaking.
- Avoid academic, archaic, or vulgar expressions.
- The two phrasal verbs must differ clearly in meaning.

Return ONLY a JSON object with exactly this shape:
{"verbs": [
  {"verb": "...", "meaning_ko": "...", "replaces": "...", "nuance_ko": "...", "example": "...", "my_line": "..."},
  {"verb": "...", "meaning_ko": "...", "replaces": "...", "nuance_ko": "...", "example": "...", "my_line": "..."}
]}

Field rules:
- verb: base form, lowercase (e.g. "wrap up").
- meaning_ko: short Korean meaning (e.g. "마무리하다").
- replaces: the generic single verb Korean learners use instead (e.g. "finish").
- nuance_ko: ONE Korean sentence on nuance or usage (casual vs formal, separable or not, when natives prefer it).
- example: one natural English sentence, 10-18 words.
- my_line: a ready-to-speak first-person sentence the learner can say in class about their own day or week, 8-18 words."""

REVIEW_SYSTEM = """You are an expert English conversation coach for Korean speakers.
Create a short morning review card for a B1-B2 learner, based on yesterday's 1:1 online English lesson.

Return ONLY a JSON object with exactly this shape:
{"focus_ko": "...",
 "read_aloud": [{"sentence": "...", "ko": "..."}, {"sentence": "...", "ko": "..."}],
 "quiz": {"question": "...", "answer": "...", "hint_ko": "..."}}

Rules:
- focus_ko: ONE Korean sentence summarizing today's review point.
- read_aloud: exactly 2 natural English sentences (8-18 words) to read aloud 3 times; ko is a natural Korean translation.
- If tutor feedback is provided, prioritize it: turn the learner's mistakes into corrected sentences and reuse useful expressions the tutor taught. Ignore greetings, links, and small talk.
- If no feedback is provided, build the sentences around the target phrasal verbs.
- quiz.question: one English sentence with exactly one blank written as "____" (four underscores), testing a target expression or a corrected mistake.
- quiz.answer: the exact words that fill the blank.
- quiz.hint_ko: a short Korean hint that does NOT reveal the answer."""


# ───────────────────────── 히스토리 ─────────────────────────
def load_json_list(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_json_list(path: Path, items: list[dict], keep: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items[-keep:], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_history() -> list[dict]:
    return load_json_list(HISTORY_PATH)


def save_history(history: list[dict]) -> None:
    save_json_list(HISTORY_PATH, history, HISTORY_KEEP)


# ───────────────────────── LLM ─────────────────────────
def post_with_retry(url: str, *, headers: dict, payload: dict, attempts: int = 3) -> dict:
    last = ""
    for i in range(attempts):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=90)
        except requests.RequestException as e:
            last = str(e)
            time.sleep(5 * (i + 1))
            continue
        if r.status_code in RETRYABLE:
            last = f"HTTP {r.status_code}: {r.text[:300]}"
            time.sleep(15 * (i + 1))   # 서버 혼잡(503 등)은 조금 기다리면 풀리는 경우가 많다
            continue
        if not r.ok:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:500]}")
        return r.json()
    raise RuntimeError(f"재시도 초과 — {last}")


def call_gemini(system: str, user: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9,
                             "maxOutputTokens": 8192},
    }
    data = post_with_retry(
        url,
        headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
        payload=payload,
    )
    try:
        parts = data["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError):
        raise RuntimeError(f"Gemini 응답 형식 이상: {json.dumps(data)[:300]}")
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def call_groq(system: str, user: str) -> str:
    payload = {
        "model": GROQ_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.9,
        "response_format": {"type": "json_object"},
        "max_completion_tokens": 8192,
    }
    if "gpt-oss" in GROQ_MODEL:
        payload["reasoning_effort"] = "low"  # 단순 생성 작업이라 추론은 짧게
    data = post_with_retry(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
        payload=payload,
    )
    return data["choices"][0]["message"]["content"]


def strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        t = t.rsplit("```", 1)[0]
    return t.strip()


def generate_json(system: str, user: str, validate) -> dict:
    available = {"gemini": ("Gemini", call_gemini) if GEMINI_API_KEY else None,
                 "groq": ("Groq", call_groq) if GROQ_API_KEY else None}
    order = LLM_ORDER + [k for k in available if k not in LLM_ORDER]
    providers = [available[k] for k in order if available.get(k)]
    if not providers:
        raise RuntimeError("GEMINI_API_KEY 또는 GROQ_API_KEY가 설정되지 않았습니다.")

    # 성공할 때까지 LLM_TIME_BUDGET초 동안 서비스를 번갈아 계속 시도한다.
    #   - 검증 실패: 이유를 알려 주고 같은 서비스에 고쳐 달라고 한다 (한 번에 최대 3회)
    #   - HTTP 오류(혼잡 등): 다음 서비스로 넘어가고, 한 바퀴 돌면 잠시 쉬었다 다시 시작
    deadline = time.monotonic() + LLM_TIME_BUDGET
    errors: list[str] = []
    rnd = 0
    while True:
        rnd += 1
        for name, fn in providers:
            feedback = ""
            for attempt in range(1, 4):
                tag = f"{name} {rnd}-{attempt}"
                try:
                    obj = json.loads(strip_fences(fn(system, user + feedback)))
                    validate(obj)
                    print(f"[LLM] {tag} 응답 OK")
                    return obj
                except ValueError as e:  # JSON 파싱·검증 실패
                    errors.append(f"{tag}: {e}")
                    print(f"[LLM] {tag} 실패: {e}", file=sys.stderr)
                    feedback = (f"\n\nYOUR PREVIOUS ANSWER WAS REJECTED: {getattr(e, 'hint', '') or e}\n"
                                "Fix this and return the complete corrected JSON object.")
                except Exception as e:  # HTTP 오류 등
                    errors.append(f"{tag}: {str(e)[:200]}")
                    print(f"[LLM] {tag} 실패: {e}", file=sys.stderr)
                    break
                if time.monotonic() > deadline:
                    break
            if time.monotonic() > deadline:
                break
        if time.monotonic() + LLM_ROUND_PAUSE > deadline:
            break
        print(f"[LLM] {rnd}번째 바퀴 실패 → {LLM_ROUND_PAUSE}초 쉬고 다시 시도", file=sys.stderr)
        time.sleep(LLM_ROUND_PAUSE)
    raise RuntimeError(f"모든 LLM 호출 실패 ({rnd}바퀴, {LLM_TIME_BUDGET // 60}분) — 최근 오류: "
                       + " | ".join(errors[-6:]))


def _require_str(d: dict, keys: list[str], where: str) -> None:
    for k in keys:
        if not isinstance(d.get(k), str) or not d[k].strip():
            raise ValueError(f"{where}.{k} 누락")


def validate_prep(obj: dict) -> None:
    verbs = obj.get("verbs")
    if not isinstance(verbs, list) or len(verbs) < 2:
        raise ValueError("verbs 항목이 2개 미만")
    for i, v in enumerate(verbs[:2]):
        _require_str(v, ["verb", "meaning_ko", "replaces", "nuance_ko", "example", "my_line"], f"verbs[{i}]")
    if verbs[0]["verb"].lower().strip() == verbs[1]["verb"].lower().strip():
        raise ValueError("두 구동사가 동일")


def validate_review(obj: dict) -> None:
    _require_str(obj, ["focus_ko"], "root")
    ra = obj.get("read_aloud")
    if not isinstance(ra, list) or len(ra) < 2:
        raise ValueError("read_aloud 항목이 2개 미만")
    for i, s in enumerate(ra[:2]):
        _require_str(s, ["sentence", "ko"], f"read_aloud[{i}]")
    quiz = obj.get("quiz") or {}
    _require_str(quiz, ["question", "answer", "hint_ko"], "quiz")
    if "__" not in quiz["question"]:
        raise ValueError("quiz.question에 빈칸(____)이 없음")


# ───────────────────────── Discord ─────────────────────────
def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def send_discord(embed: dict) -> None:
    payload = {"username": "English Coach", "embeds": [embed]}
    if DRY_RUN:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if not DISCORD_WEBHOOK_URL:
        raise RuntimeError("DISCORD_WEBHOOK_URL이 설정되지 않았습니다.")
    r = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"Discord 발송 실패 HTTP {r.status_code}: {r.text[:300]}")
    print("[Discord] 발송 완료")


def notify_failure(mode: str, err: Exception) -> None:
    if DRY_RUN or not DISCORD_WEBHOOK_URL:
        return
    label = {"prep": "수업 전 치트시트", "review": "아침 복습 카드", "articles": "오늘의 아티클",
             "translate": "복사용 텍스트"}.get(mode, mode)
    try:
        requests.post(
            DISCORD_WEBHOOK_URL,
            json={"username": "English Coach", "embeds": [{
                "title": f"⚠️ {label} 생성 실패",
                "description": clip(f"```{err}```", 1500) + "\nGitHub Actions 로그를 확인해 주세요.",
                "color": 0xED4245,
            }]},
            timeout=15,
        )
    except requests.RequestException:
        pass


def fetch_feedback(since: datetime) -> str:
    """봇 토큰이 있으면 `since` 이후 채널에 사람이 올린 메시지(+ .txt 첨부)를 모은다."""
    if not (DISCORD_BOT_TOKEN and DISCORD_CHANNEL_ID):
        print("[Feedback] 봇 미설정 → 전날 표현으로 복습")
        return ""
    headers = {"Authorization": f"Bot {DISCORD_BOT_TOKEN}"}
    try:
        r = requests.get(
            f"https://discord.com/api/v10/channels/{DISCORD_CHANNEL_ID}/messages",
            headers=headers, params={"limit": 50}, timeout=30,
        )
        r.raise_for_status()
    except requests.RequestException as e:
        print(f"[Feedback] 메시지 조회 실패 → 전날 표현으로 복습: {e}", file=sys.stderr)
        return ""

    chunks: list[tuple[datetime, str]] = []
    for m in r.json():
        if m.get("webhook_id") or (m.get("author") or {}).get("bot"):
            continue
        ts = datetime.fromisoformat(m["timestamp"])
        if ts < since:
            continue
        parts = [(m.get("content") or "").strip()]
        # 2000자 넘는 붙여넣기는 Discord가 message.txt 첨부로 바꾸므로 함께 읽는다
        for att in m.get("attachments", []):
            if att.get("filename", "").endswith(".txt") and att.get("size", 0) < 200_000:
                try:
                    parts.append(requests.get(att["url"], timeout=30).text.strip())
                except requests.RequestException:
                    pass
        text = "\n".join(p for p in parts if p)
        if text:
            chunks.append((ts, text))

    chunks.sort(key=lambda x: x[0])
    joined = "\n---\n".join(t for _, t in chunks)
    print(f"[Feedback] 메시지 {len(chunks)}개, {len(joined)}자 수집")
    return joined[-FEEDBACK_MAX_CHARS:]


# ───────────────────────── Phase 1: 수업 전 ─────────────────────────
def build_prep_embed(verbs: list[dict], now_kst: datetime) -> dict:
    fields = []
    for i, v in enumerate(verbs, 1):
        value = (
            f"• **뉘앙스:** `{v['replaces']}` 대신 → {v['nuance_ko']}\n"
            f"• **예문:** \"{v['example']}\"\n"
            f"• **내 대사 치트키:** \"{v['my_line']}\""
        )
        fields.append({"name": clip(f"{i}. {v['verb']} ({v['meaning_ko']})", 256),
                       "value": clip(value, 1024), "inline": False})
    opener = (f"\"Before we jump into the article, I'm trying to use "
              f"'{verbs[0]['verb']}' and '{verbs[1]['verb']}' today!\"")
    fields.append({"name": "🗣️ 튜터에게 던질 첫 마디", "value": clip(opener, 1024), "inline": False})
    return {
        "title": f"🎯 [오늘의 {CLASS_TIME} 회화 치트키]",
        "color": 0x5865F2,
        "fields": fields,
        "footer": {"text": f"{now_kst:%Y-%m-%d} ({WEEKDAYS_KO[now_kst.weekday()]}) · 수업 후 피드백은 이 채널에 붙여넣기"},
        "timestamp": now_kst.astimezone(timezone.utc).isoformat(),
    }


def run_prep() -> None:
    history = load_history()
    recent = sorted({v["verb"].lower() for h in history[-AVOID_LOOKBACK:] for v in h.get("verbs", [])})
    now = datetime.now(timezone.utc)
    now_kst = now.astimezone(KST)

    user = (
        f"Today is {now_kst:%A, %Y-%m-%d}. Loose theme for variety: {random.choice(THEMES)}.\n"
        f"Do NOT use any of these recently used phrasal verbs: {', '.join(recent) or '(none)'}."
    )
    obj = generate_json(PREP_SYSTEM, user, validate_prep)
    verbs = [{k: v[k].strip() for k in ("verb", "meaning_ko", "replaces", "nuance_ko", "example", "my_line")}
             for v in obj["verbs"][:2]]
    for v in verbs:
        if v["verb"].lower() in recent:
            print(f"[WARN] 최근 출제된 표현 재등장: {v['verb']}", file=sys.stderr)

    send_discord(build_prep_embed(verbs, now_kst))

    if not DRY_RUN:
        history.append({"date": now_kst.date().isoformat(), "sent_at": now.isoformat(), "verbs": verbs})
        save_history(history)
        print(f"[History] 저장 완료 ({len(history)}건)")


# ───────────────────────── Phase 3: 아침 복습 ─────────────────────────
def build_review_embed(obj: dict, source: str, now_kst: datetime) -> dict:
    ra = obj["read_aloud"][:2]
    read_value = "\n".join(f"**{i}.** {s['sentence']}\n　↳ {s['ko']}" for i, s in enumerate(ra, 1))
    q = obj["quiz"]
    quiz_value = f"{q['question']}\n💡 힌트: {q['hint_ko']}\n✅ 정답: ||{q['answer']}||"
    return {
        "title": "🌅 [아침 복습 카드]",
        "description": clip(f"{obj['focus_ko']}\n-# {source}", 4096),
        "color": 0xFEE75C,
        "fields": [
            {"name": "🔁 소리 내어 3번 읽기", "value": clip(read_value, 1024), "inline": False},
            {"name": "✏️ 빈칸 채우기", "value": clip(quiz_value, 1024), "inline": False},
        ],
        "footer": {"text": f"{now_kst:%Y-%m-%d} ({WEEKDAYS_KO[now_kst.weekday()]})"},
        "timestamp": now_kst.astimezone(timezone.utc).isoformat(),
    }


def run_review() -> None:
    history = load_history()
    now = datetime.now(timezone.utc)
    now_kst = now.astimezone(KST)
    last = history[-1] if history else None

    since = datetime.fromisoformat(last["sent_at"]) if last else now - timedelta(hours=16)
    feedback = fetch_feedback(since)

    targets = list(last["verbs"]) if last else []
    older = [v for h in history[-30:-1] for v in h.get("verbs", [])]
    if older:
        targets.append(random.choice(older))  # 간격 반복용으로 예전 표현 1개 추가
    target_txt = "\n".join(f"- {v['verb']} ({v['meaning_ko']}): {v['example']}" for v in targets) \
        or "- (none — choose 2 useful everyday phrasal verbs yourself)"

    if feedback:
        source = "어제 튜터 피드백 기반"
        user = (f"Target phrasal verbs from yesterday:\n{target_txt}\n\n"
                f"Tutor feedback / chat log from yesterday's lesson:\n<<<\n{feedback}\n>>>")
    else:
        source = "어제 치트키 표현 복습 (피드백 없음)"
        user = f"No tutor feedback was provided. Target phrasal verbs:\n{target_txt}"

    obj = generate_json(REVIEW_SYSTEM, user, validate_review)
    send_discord(build_review_embed(obj, source, now_kst))


# ───────────────────────── 오늘의 아티클 (소스로 직접 작성 → 저널 스타일 PDF) ─────────────────────────
ARTICLE_MIN_WORDS, ARTICLE_MAX_WORDS = 200, 450   # 목표는 250-350 단어, 검증은 여유 있게
VOCAB_N = 10
ARTICLE_COUNT = int(env("ARTICLE_COUNT", "3"))   # 아침마다 보낼 아티클 수 (서로 다른 소스·섹션)
ISSUE_START = env("ISSUE_START", "2026-12-08")   # 이 날짜부터 보낸 아티클로 No. 번호를 센다 (첫 호 = No. 1)
OUT_DIR = ROOT / "out"
# 토픽은 이 목록 중 하나만 쓴다 (하루 안에서 겹치지 않게). LIGHT_TOPICS 중 하나는 매일 꼭 들어간다.
# 토픽 → 범위 설명 (AI가 이 설명을 보고 분류한다)
TOPIC_GUIDE = {
    "Tech": "AI, apps, gadgets, the internet, and how people or companies use technology",
    "Business": "companies, startups, brands, products, marketing, exports and entrepreneurs",
    "Economics": "the economy as a whole: prices, interest rates, markets, investment, jobs data, trade policy",
    "Science": "research and discoveries in physics, chemistry, biology and similar fields",
    "Space": "astronomy, planets, rockets and space exploration",
    "Health": "the body, medicine, illness, fitness and wellbeing",
    "Psychology": "the mind, emotions, habits, personality and how people think and behave",
    "Environment": "climate, nature, pollution, energy and sustainability",
    "Education": "schools, universities, learning and studying, including languages",
    "Work": "careers, workplaces, office life, remote work and job hunting",
    "Society": "social trends, generations, communities, cities and everyday social issues",
    "Crime": "crime, scams, police and safety",
    # 가벼운 토픽
    "Lifestyle": "daily routines, home, self-care, small habits and modern living",
    "Food": "food, drinks, cafes, cooking and eating out",
    "Travel": "trips, places, holidays and getting around",
    "Animals": "pets and wildlife",
    "Hobbies": "games, crafts, collecting, outdoor activities and other pastimes",
    "Pop Culture": "movies, TV, music, celebrities, internet trends and memes",
    "Sports": "sports, athletes, matches and fitness events",
    "Arts": "art, design, books, museums and performances",
    "Fashion": "clothes, style, beauty and trends",
}
LIGHT_TOPICS = ["Lifestyle", "Food", "Travel", "Animals", "Hobbies", "Pop Culture", "Sports", "Arts", "Fashion"]
TOPICS = [t for t in TOPIC_GUIDE if t not in LIGHT_TOPICS]
ALL_TOPICS = TOPICS + LIGHT_TOPICS                            # DRY_RUN일 때 PDF를 남겨 두는 곳 (git 제외)

ARTICLE_SYSTEM = """You are a features writer for an English-language magazine and an English coach for a Korean B1-B2 learner who enjoys current, youth-friendly topics.
Using the SOURCE material below only as background, write ONE original magazine-style feature for the learner to read before a 1:1 online English lesson. It will be printed like a page in an international magazine.

Return ONLY a JSON object with exactly this shape:
{"topic": "...", "title": "...", "deck": "...", "topic_ko": "...", "summary_ko": "...",
 "paragraphs": ["...", "...", "...", "..."],
 "pull_quote": "...",
 "vocab": [{"type": "word", "word": "...", "in_text": "...", "meaning_ko": "...", "definition_en": "...", "example": "..."}],
 "questions": ["...", "...", "...", "...", "..."]}

Rules:
- topic: the broad section, EXACTLY one of the names below. Pick the one that matches the MAIN subject of YOUR article (e.g. a story about using AI tools is Tech even if the users are businesses; a story about one company or startup is Business; Economics is only for the economy as a whole). Never invent a new one.
{topics}
- title: a sharp, magazine-style English headline in Title Case (at most 10 words). Do not copy the source title.
- deck: a one-sentence subtitle (15-28 words) that makes the reader want to keep reading.
- topic_ko: the topic as a short Korean keyword phrase (about 15 characters, e.g. "AI와 일자리의 미래").
- summary_ko: 2 natural Korean sentences summarizing what YOUR article is about.
- paragraphs: exactly 5 paragraphs of 55-70 words each (250-350 words in total; count them — articles under 250 words are rejected). Level B1-B2: clear sentences of 12-20 words, natural, lively English with a few useful phrasal verbs and collocations. Write it in your own words; never copy sentences from the source.
- Tone: light, curious and friendly — something a young adult would enjoy chatting about over coffee. Avoid politics, conflict and tragedy; if the source touches them, focus on the everyday, human or practical angle instead.
- Structure: a vivid opening hook → what happened or what the idea is → why it matters / different views → a closing thought or question that invites discussion.
- pull_quote: one striking sentence (at most 20 words) taken word for word from YOUR paragraphs, without quotation marks.
- The source may be in English or Korean; always write in English.
- Facts: only use names, numbers, dates and claims that appear in the source. If the source is thin, write a thoughtful piece about the topic and do NOT invent specific facts, quotes or statistics.
- If the source is a TED talk, write a feature about the talk's big idea: mention the speaker by name and the event, describe only what the description says the talk covers, and add broader context the reader can relate to. Never invent what the speaker said or quote them.
- vocab: exactly 10 items (B1-C1) taken from YOUR article, usable in everyday conversation:
  * first 5 with type "word": useful single words, collocations or idioms (e.g. "substantial", "steadily", "pay the price", "a growing body of"), but NOT phrasal verbs. word = dictionary form.
  * then 5 with type "phrasal_verb": true phrasal verbs (verb + particle such as up/off/out/down/on/into), e.g. "level off", "back up", "soak up". word = base form only, without objects (write "put on", not "put on weight"). Make sure the article naturally uses at least 5 different phrasal verbs.
  * in_text: the exact form as it appears in the article (e.g. word "soak up" → in_text "soaks up"; "back up" → "back him up").
  * meaning_ko is short; definition_en is a short learner's-dictionary-style English definition (at most 14 words, no Korean); example is one new natural English sentence (at most 10 words).
- questions: exactly 5 open-ended small-talk questions in English (8-16 words each) for discussing the article with a tutor, going from easy and personal to opinion-based.""".replace("{topics}", "\n".join(f"  * {t}: {d}" for t, d in TOPIC_GUIDE.items()))


def article_words(a: dict) -> int:
    return sum(len(p.split()) for p in a.get("paragraphs", []) if isinstance(p, str))


def validate_article(obj: dict) -> None:
    _require_str(obj, ["topic", "title", "deck", "topic_ko", "summary_ko"], "root")
    canon = {t.lower(): t for t in ALL_TOPICS}
    t = canon.get(obj["topic"].strip().lower())
    if not t:
        e = ValueError(f"토픽 목록 밖: {obj['topic']}")
        e.hint = f"topic must be exactly one of: {', '.join(ALL_TOPICS)} (you gave \"{obj['topic']}\")."
        raise e
    obj["topic"] = t
    paras = obj.get("paragraphs")
    if not isinstance(paras, list) or len([p for p in paras if isinstance(p, str) and p.strip()]) < 3:
        raise ValueError("paragraphs 3개 미만")
    n = article_words(obj)
    if not ARTICLE_MIN_WORDS <= n <= ARTICLE_MAX_WORDS:
        e = ValueError(f"본문 {n}단어 (허용 {ARTICLE_MIN_WORDS}-{ARTICLE_MAX_WORDS})")
        e.hint = (f"the article has only {n} words; it must be 250-350 words. Add about {300 - n} words: "
                  "more detail, an example, or another point of view." if n < ARTICLE_MIN_WORDS else
                  f"the article has {n} words; shorten it to 250-350 words.")
        raise e
    voc = obj.get("vocab")
    if not isinstance(voc, list) or len(voc) < VOCAB_N:
        raise ValueError(f"vocab {VOCAB_N}개 미만")
    for j, v in enumerate(voc[:VOCAB_N]):
        _require_str(v, ["word", "meaning_ko", "definition_en", "example"], f"vocab[{j}]")
    for v in voc:   # 한 단어짜리를 구동사로 표시했으면 단어·표현으로 옮긴다
        if str(v.get("type", "")).lower().startswith("phrasal") and len(str(v.get("word", "")).split()) < 2:
            v["type"] = "word"
    kinds = [str(v.get("type", "")).lower() for v in voc[:VOCAB_N]]
    singles = [v for v, k in zip(voc, kinds) if k == "word"]
    pvs = [v for v, k in zip(voc, kinds) if k.startswith("phrasal")]
    if len(singles) != VOCAB_N // 2 or len(pvs) != VOCAB_N // 2:
        e = ValueError(f"vocab 단어 {len(singles)}개·구동사 {len(pvs)}개 (각 {VOCAB_N // 2}개 필요)")
        e.hint = (f"vocab must have exactly 5 type \"word\" items and 5 type \"phrasal_verb\" items "
                  f"(you gave {len(singles)} and {len(pvs)}). A phrasal verb is verb + particle like \"level off\"; "
                  "if needed, rewrite a sentence of the article so it uses another phrasal verb.")
        raise e
    qs = obj.get("questions")
    if not isinstance(qs, list) or len([q for q in qs if isinstance(q, str) and q.strip()]) < 5:
        raise ValueError("questions 5개 미만")


def clean_article(obj: dict) -> dict:
    return {
        "kicker": obj["topic"],   # 지면 상단 섹션 표시도 같은 큰 토픽을 쓴다
        "topic": obj["topic"],
        "title": obj["title"].strip(),
        "deck": obj["deck"].strip(),
        "topic_ko": obj["topic_ko"].strip(),
        "summary_ko": obj["summary_ko"].strip(),
        "paragraphs": [p.strip() for p in obj["paragraphs"] if isinstance(p, str) and p.strip()],
        "pull_quote": (obj.get("pull_quote") or "").strip() if isinstance(obj.get("pull_quote"), str) else "",
        "vocab": [{"type": "phrasal_verb" if str(v.get("type", "")).lower().startswith("phrasal") else "word",
                   "in_text": (v.get("in_text") or "").strip() if isinstance(v.get("in_text"), str) else "",
                   **{k: v[k].strip() for k in ("word", "meaning_ko", "definition_en", "example")}}
                  for v in obj["vocab"][:VOCAB_N]],
        "questions": [q.strip() for q in obj["questions"] if isinstance(q, str) and q.strip()][:5],
    }


def source_line(c: "art.Candidate") -> str:
    """출처 이름 (PDF에서는 이 이름에 원문 링크가 걸린다)"""
    label = art.SOURCE_LABELS.get(c.source, c.source)
    if c.source == "ted" and c.speaker:
        return f"{label} · {c.speaker}"
    return label


def build_article_embed(c: "art.Candidate", a: dict, png_name: str) -> dict:
    """예전 아티클 카드 형식: 출처·날짜 / 주제 / 한국어 요약 / 단어(뜻+예문) / 스몰톡 질문"""
    def vocab_lines(items):
        return "\n".join(f"`{v['word']}` {v['meaning_ko']}\n　↳ *{v['example']}*" for v in items)

    when = f"{c.published:%Y-%m-%d}" if c.published else "날짜 미상"
    desc = f"**{source_line(c)}** · {when} · {article_words(a)} words\n🏷️ **{a['topic_ko']}**"
    if a.get("summary_ko"):
        desc += f"\n{a['summary_ko']}"
    words = [v for v in a["vocab"] if v.get("type") != "phrasal_verb"]
    pvs = [v for v in a["vocab"] if v.get("type") == "phrasal_verb"]
    fields = []
    if words:
        fields.append({"name": f"📝 Words & Expressions {len(words)}", "value": clip(vocab_lines(words), 1024),
                       "inline": False})
    if pvs:
        fields.append({"name": f"🔗 Phrasal Verbs {len(pvs)}", "value": clip(vocab_lines(pvs), 1024),
                       "inline": False})
    questions = "\n".join(f"**{n}.** {q}" for n, q in enumerate(a["questions"], 1))
    fields.append({"name": f"💬 Small talk {len(a['questions'])}", "value": clip(questions, 1024), "inline": False})
    return {
        "title": clip(a["title"], 256),
        "url": c.url,
        "color": art.SOURCE_COLORS.get(c.source, 0x99AAB5),
        "description": clip(desc, 4096),
        "fields": fields,
        "thumbnail": {"url": f"attachment://{png_name}"},
        "footer": {"text": "제목을 누르면 원문 기사 · 전체 기사와 영영 단어장은 PDF에"},
    }


def send_discord_content(content: str, embeds: list[dict] | None = None, flags: int = 0,
                         files: list[Path] | None = None) -> dict:
    """발송 후 Discord 메시지 객체(id, channel_id 포함)를 돌려준다. flags=4 → 링크 미리보기 숨김"""
    payload = {"username": "English Coach", "content": content, "embeds": embeds or [],
               "allowed_mentions": {"parse": []}}
    if flags:
        payload["flags"] = flags
    if DRY_RUN:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        for f in files or []:
            print(f"[DRY_RUN] 첨부 파일: {f}")
        return {}
    if not DISCORD_WEBHOOK_URL:
        raise RuntimeError("DISCORD_WEBHOOK_URL이 설정되지 않았습니다.")
    if files:
        mime = {".pdf": "application/pdf", ".png": "image/png"}
        multipart = {f"files[{i}]": (f.name, f.read_bytes(), mime.get(f.suffix, "application/octet-stream"))
                     for i, f in enumerate(files)}
        r = requests.post(DISCORD_WEBHOOK_URL, params={"wait": "true"},
                          data={"payload_json": json.dumps(payload)}, files=multipart, timeout=60)
    else:
        r = requests.post(DISCORD_WEBHOOK_URL, params={"wait": "true"}, json=payload, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"Discord 발송 실패 HTTP {r.status_code}: {r.text[:300]}")
    try:
        return r.json()
    except ValueError:
        return {}


def validate_article_unlike(taken: list[dict], light: bool = False):
    """같은 날 먼저 쓴 기사들과 토픽이 겹치지 않는지, 가벼운 기사면 가벼운 토픽인지도 확인한다."""
    def _v(obj: dict) -> None:
        validate_article(obj)
        if light and obj["topic"] not in LIGHT_TOPICS:
            e = ValueError(f"가벼운 기사인데 토픽이 {obj['topic']}")
            e.hint = (f"this is the LIGHT article, so topic must be one of: {', '.join(LIGHT_TOPICS)}. "
                      "Rewrite it with a cozy, everyday angle.")
            raise e
        if any(obj["topic"] == t["topic"] for t in taken):
            e = ValueError(f"토픽 중복: {obj['topic']}")
            e.hint = (f"the topic \"{obj['topic']}\" is already used today. Choose a different topic "
                      f"(not any of: {', '.join(t['topic'] for t in taken)}) and a clearly different angle.")
            raise e
    return _v


LIGHT_NOTE = ("\n\nTHIS IS TODAY'S LIGHT ARTICLE: something easy and fun to chat about over a cup of coffee "
              f"(topic must be one of: {', '.join(LIGHT_TOPICS)}). No economics, markets, politics or hard news; "
              "keep it cozy, everyday and personal.")


def run_articles() -> None:
    if not ARTICLE_WEIGHTS:
        raise RuntimeError("ARTICLE_WEIGHTS 설정이 비어 있습니다.")
    now_kst = datetime.now(KST)
    today = now_kst.date()
    sent = load_json_list(ARTICLES_HISTORY_PATH)
    used = {art.norm_url(x["url"]) for x in sent if x.get("url")}
    recent_topics = [x["card"]["title"] for x in sent[-30:] if (x.get("card") or {}).get("title")]
    # 하루 = 1호. 같은 날 다시 보내면 같은 호수를 쓴다. 기사는 A·B·C로 구분.
    days = {x.get("sent_date") for x in sent if (x.get("card") or {}).get("type") == "generated"
            and x.get("sent_date", "") >= ISSUE_START and x.get("sent_date") != today.isoformat()}
    issue_no = len(days) + 1

    pools = art.collect_all(list(ARTICLE_WEIGHTS))
    # 최근 기사만 쓴다: 일반 소스는 7일 (한국 시간 기준, 날짜를 모르는 기사는 뺀다). TED는 기간 제한 없음.
    # 그래도 후보가 아티클 수보다 적은 날만 최근 3개월까지 넓힌다.
    def within(days: int) -> dict:
        lo = today - timedelta(days=days)
        return {s: [c for c in lst if art.norm_url(c.url) not in used
                    and (s == "ted" or (c.published and lo <= c.published <= today))]
                for s, lst in pools.items()}

    widened = False
    pools_y = within(7)
    n_y = sum(len(v) for s, v in pools_y.items() if ARTICLE_WEIGHTS.get(s, 0) > 0)
    print("[Articles] 최근 기사(7일, TED는 전체): " + ", ".join(f"{s} {len(v)}" for s, v in pools_y.items()))
    if n_y < ARTICLE_COUNT:
        pools_y, widened = within(art.RECENT_DAYS), True
        print("[Articles] 최근 기사가 부족해 3개월로 넓힘")
    pools = pools_y
    # 1) 가벼운 기사 후보 (제목·요약으로 판별) — 최근 기사 우선, 실패 대비 3개까지
    rng = random.Random()
    #    기사가 많은 소스가 유리하지 않도록, 일반 기사처럼 소스를 가중치로 먼저 뽑고 그 안에서 고른다.
    light_pools = {s: [c for c in lst if art.is_light(c)] for s, lst in pools.items()}
    light = art.choose(light_pools, ARTICLE_WEIGHTS, used, k=3, today=today, rng=rng)
    # 2) 나머지는 기존처럼 소스 가중치로 (가벼운 후보는 빼고). 실패 대비 여유분 포함
    used_rest = used | {art.norm_url(c.url) for c in light}
    picks = art.choose(pools, ARTICLE_WEIGHTS, used_rest, k=ARTICLE_COUNT + 2, today=today, rng=rng)
    print(f"[Articles] 가벼운 후보 {len(light)}개, 일반 후보 {len(picks)}개")
    if not picks and not light:
        raise RuntimeError("모든 소스에서 새 기사를 찾지 못했습니다. --mode sources 로 점검해 주세요.")

    done: list[tuple["art.Candidate", dict]] = []
    errors: list[str] = []
    light_done: list[tuple["art.Candidate", dict]] = []

    def attempt(c: "art.Candidate", is_light: bool) -> bool:
        art.enrich(c)
        if not c.title:
            c.title = art.title_from_slug(c.url)
        excerpt = (c.text or c.description or "(no text available — title only)")[:4000]
        user = (f"SOURCE ({art.SOURCE_LABELS.get(c.source, c.source)})\n"
                f"title: {c.title}\ndate: {c.published or 'unknown'}\ntext: {excerpt}")
        if recent_topics:
            user += ("\n\nRecent article titles (choose a different angle and headline):\n"
                     + "\n".join(f"- {t}" for t in recent_topics))
        taken = [a for _, a in light_done + done]
        if taken:
            user += ("\n\nOther articles in today's issue (use a DIFFERENT topic and a clearly different angle):\n"
                     + "\n".join(f"- topic: {a['topic']} / title: {a['title']}" for a in taken))
        if is_light:
            user += LIGHT_NOTE
        try:
            a = clean_article(generate_json(ARTICLE_SYSTEM, user, validate_article_unlike(taken, is_light)))
        except Exception as e:  # 하나가 실패해도 나머지는 보낸다
            errors.append(f"{c.source}: {e}")
            print(f"[Articles] {c.source} 생성 실패 → 다음 후보로: {e}", file=sys.stderr)
            return False
        (light_done if is_light else done).append((c, a))
        recent_topics.append(a["title"])
        return True

    # 가벼운 기사 1개를 먼저 확보한다. 가벼운 후보가 없거나 다 실패하면 일반 후보를 가벼운 각도로 쓰게 한다.
    for c in light:
        if attempt(c, True):
            break
    if not light_done:
        for _ in range(2):
            if picks and attempt(picks.pop(0), True):
                break
    # 나머지 자리는 일반 기사로 (되도록 가벼운 기사와 다른 소스에서)
    need = ARTICLE_COUNT - len(light_done)
    taken_src = {c.source for c, _ in light_done}
    picks.sort(key=lambda c: c.source in taken_src)
    for c in picks:
        if len(done) >= need:
            break
        attempt(c, False)
    done = done + light_done   # 가벼운 기사는 맨 마지막 (커피 타임)
    if not done:
        raise RuntimeError("아티클을 하나도 만들지 못했습니다 — " + " | ".join(errors)[-1200:])

    letters = "ABCDEFGHIJ"
    posted = []
    with tempfile.TemporaryDirectory() as tmp:
        out = OUT_DIR if DRY_RUN else Path(tmp)
        for i, (c, a) in enumerate(done):
            no = f"{issue_no}-{letters[i]}" if len(done) > 1 else str(issue_no)
            pdf, png = journal.render_files(a, out, issue_no=no, day=today, source_line=source_line(c),
                                            source_url=c.url, stem=f"The-Morning-Reader-No{no}-{today:%Y-%m-%d}")
            header = ""
            if i == 0:
                header = (f"📰 **[오늘의 아티클 {len(done)}선]** {today:%Y-%m-%d} ({WEEKDAYS_KO[today.weekday()]})"
                          f" · No. {issue_no}\n-# 마음에 드는 기사에 이모지를 달아 두세요."
                          + (f"\n-# ⚠️ {ARTICLE_COUNT - len(done)}개는 생성에 실패했어요." if len(done) < ARTICLE_COUNT else "")
                          + ("\n-# ℹ️ 최근 1주일 기사가 부족해서 3개월 안의 기사도 골랐어요." if widened else ""))
            embed = build_article_embed(c, a, png.name)
            embed["title"] = clip(f"{letters[i]}. {a['title']}", 256) if len(done) > 1 else embed["title"]
            msg = send_discord_content(header, [embed], files=[png, pdf])
            posted.append((c, a, msg))
            print(f"[Articles] 발송 {no}: {c.source} → {a['title']} ({article_words(a)} words)")
            time.sleep(1)

    if not DRY_RUN:
        for c, a, msg in posted:
            sent.append({"url": c.url, "title": c.title, "source": c.source,
                         "published": c.published.isoformat() if c.published else None,
                         "level": c.level, "sent_date": today.isoformat(),
                         "message_id": msg.get("id"), "channel_id": msg.get("channel_id"),
                         "card": {"type": "generated", **a}})
        save_json_list(ARTICLES_HISTORY_PATH, sent, 3000)


# ───────────────────────── 복사용 텍스트 (카드에 반응을 달면 발송) ─────────────────────────
TRANSLATE_LOOKBACK_DAYS = 7


BLANK = "\u200b"  # 보이지 않는 문자. 빈 줄을 그냥 두면 디스코드에서 복사할 때 사라진다.


def format_english_card(e: dict) -> str:
    card = e["card"]
    if card.get("type") == "generated":   # 직접 작성한 아티클 → 튜터에게 붙여넣기 좋은 평문
        lines = [card["title"], BLANK]
        for p in card["paragraphs"]:
            lines += [p, BLANK]
        lines.append(f"[Vocab {len(card['vocab'])}]")
        for v in card["vocab"]:
            lines += [f"• {v['word']} : {v['definition_en']}", f"↳ {v['example']}", BLANK]
        lines.append("[Small talk 5]")
        lines += [f"{n}. {q}" for n, q in enumerate(card["questions"], 1)]
        return "\n".join(lines)
    # 예전 형식(기사 링크 추천 카드)
    meta = [art.SOURCE_LABELS.get(e.get("source"), e.get("source") or "")]
    if e.get("published"):
        d = date.fromisoformat(e["published"])
        meta.append(f"{d:%b} {d.day}, {d.year}")
    if e.get("level"):
        meta.append(f"Level {e['level']}")
    lines = [e["url"]]
    if e.get("title"):
        lines.append(e["title"])
    lines += [BLANK, " · ".join(meta), card["topic_en"], BLANK, card["summary_en"], BLANK, "[Vocab 7]"]
    for v in card["vocab"]:
        lines += [f"• {v['word']} : {v['definition_en']}", f"↳ {v['example']}", BLANK]
    lines.append("[Small talk 5]")
    lines += [f"{n}. {q}" for n, q in enumerate(card["questions"], 1)]
    return "\n".join(lines)


def split_for_discord(text: str, limit: int = 1900) -> list[str]:
    """[Vocab] / [Small talk 5] 경계 → 빈 줄 경계 순으로 잘라 limit 이하 조각으로 나눈다."""
    if len(text) <= limit:
        return [text]
    parts, rest = [], text
    while len(rest) > limit:
        window = rest[:limit]
        cut = max(window.rfind("\n[Vocab 7]"), window.rfind("\n[Small talk 5]"))
        if cut <= limit // 3:
            cut = window.rfind(f"\n{BLANK}\n")
        if cut <= 0:
            cut = window.rfind("\n")
        if cut <= 0:
            cut = limit
        parts.append(rest[:cut].rstrip().removesuffix(BLANK).rstrip())
        rest = rest[cut:].lstrip("\n").removeprefix(BLANK).lstrip("\n")
    parts.append(rest)
    return [p for p in parts if p.strip()]


def get_discord_message(channel_id: str, message_id: str) -> dict | None:
    r = requests.get(f"https://discord.com/api/v10/channels/{channel_id}/messages/{message_id}",
                     headers={"Authorization": f"Bot {DISCORD_BOT_TOKEN}"}, timeout=20)
    if r.status_code == 404:
        return None
    if r.status_code == 429:
        time.sleep(float(r.json().get("retry_after", 2)) + 0.5)
        return get_discord_message(channel_id, message_id)
    r.raise_for_status()
    return r.json()


def run_translate() -> None:
    if not DISCORD_BOT_TOKEN:
        raise RuntimeError("DISCORD_BOT_TOKEN이 없어 카드 반응을 확인할 수 없습니다.")
    sent = load_json_list(ARTICLES_HISTORY_PATH)
    since = datetime.now(KST).date() - timedelta(days=TRANSLATE_LOOKBACK_DAYS)
    targets = [e for e in sent if e.get("message_id") and e.get("channel_id") and e.get("card")
               and not e.get("translated") and date.fromisoformat(e["sent_date"]) >= since]
    done = 0
    for e in targets:
        msg = get_discord_message(e["channel_id"], e["message_id"])
        if not msg or not any(r.get("count", 0) > 0 for r in msg.get("reactions", [])):
            continue
        for part in split_for_discord(format_english_card(e)):
            send_discord_content(part, flags=4)
            time.sleep(1)
        e["translated"] = datetime.now(KST).isoformat(timespec="minutes")
        done += 1
    print(f"[Translate] 확인 {len(targets)}개 · 복사용 텍스트 발송 {done}개")
    if done and not DRY_RUN:
        save_json_list(ARTICLES_HISTORY_PATH, sent, 3000)


def run_sources() -> None:
    today = datetime.now(KST).date()
    print(f"가중치: {ARTICLE_WEIGHTS}")
    pools = art.collect_all(list(ARTICLE_WEIGHTS) or list(art.COLLECTORS))
    for s, lst in pools.items():
        recent = sum(1 for c in lst if art.tier(c, today) == 0)
        undated = sum(1 for c in lst if c.published is None)
        print(f"\n=== {s}: 후보 {len(lst)}개 (최근 3개월 {recent}, 날짜 미상 {undated})")
        for c in sorted(lst, key=lambda c: c.published or date.min, reverse=True)[:5]:
            print(f"  {c.published or '----------'}  {clip(c.title or '-', 70)}\n      {c.url}")


# ───────────────────────── main ─────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["prep", "review", "articles", "morning", "sources", "translate"], required=True)
    mode = parser.parse_args().mode
    if mode == "sources":
        run_sources()
        return
    jobs = {"prep": [("prep", run_prep)], "review": [("review", run_review)],
            "articles": [("articles", run_articles)], "translate": [("translate", run_translate)],
            "morning": [("review", run_review), ("articles", run_articles)]}[mode]
    failed = False
    for label, fn in jobs:  # morning: 한쪽이 실패해도 다른 쪽은 발송
        try:
            fn()
        except Exception as e:
            print(f"[ERROR] {label}: {e}", file=sys.stderr)
            notify_failure(label, e)
            failed = True
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()

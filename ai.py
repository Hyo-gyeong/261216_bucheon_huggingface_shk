"""Hugging Face 호출 모음: 시나리오(LLM) + 이미지 편집(사진 → 캐릭터 → 컷·스티커).
오류는 종류별로 처리한다: 일시 오류는 재시도, 키·크레딧 문제는 안내, 안 되면 대체 모델."""
import io
import json
import sys
import time

import requests
from huggingface_hub import InferenceClient
from huggingface_hub.utils import HfHubHTTPError
from PIL import Image

import config


class AIError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 한국어 오류 메시지를 담는다."""


class FatalAIError(AIError):
    """재시도·대체 모델로도 해결되지 않는 오류(토큰·크레딧)."""


class QuotaError(AIError):
    """한도 소진(오래 풀리지 않는 429). 같은 모델로 다시 요청하지 않고 대체 모델로 넘어간다."""


def _retry_after(e):
    """429 응답의 Retry-After 헤더(초). 없거나 읽을 수 없으면 None."""
    try:
        return float(e.response.headers.get("retry-after"))
    except (AttributeError, TypeError, ValueError):
        return None


def _call(fn, label):
    """오류 종류별 처리:
    - 401/403 토큰 오류, 402 크레딧 부족: 바로 중단 (FatalAIError)
    - 429: 곧(MAX_AUTO_WAIT 초 이내) 풀리는 분당 제한이면 그만큼 기다렸다 재시도, 오래 걸리면 한도 소진(QuotaError)
    - 5xx·네트워크·이상한 응답: 기다렸다 재시도
    - 400/404/422: 모델 이름·요청 형식 문제 (재시도 없음)"""
    last, wait = None, None
    for attempt in range(config.MAX_RETRY + 1):
        wait = None
        try:
            return fn()
        except HfHubHTTPError as e:
            status = getattr(e.response, "status_code", None)
            if status in (401, 403):
                raise FatalAIError("HF_TOKEN 이 없거나 권한이 없습니다. .env 의 HF_TOKEN 을 확인하세요.") from e
            if status == 402:
                raise FatalAIError("Hugging Face 크레딧이 부족합니다. 결제·크레딧을 확인하세요.") from e
            if status in (400, 404, 422):
                raise AIError(f"{label}: 모델 이름이나 요청 형식이 맞지 않습니다 (HTTP {status}).") from e
            if status == 429:                                   # 한도(rate limit) 구분
                wait = _retry_after(e)
                if wait is None or wait > config.MAX_AUTO_WAIT:
                    raise QuotaError(f"{label}: 사용 한도를 모두 썼습니다 (429).") from e
            last = e
        except (requests.RequestException, TimeoutError) as e:
            last = e
        except (KeyError, IndexError, TypeError, ValueError) as e:
            # 제공자(fal-ai)가 이미지 대신 오류·거절 응답을 준 경우 (예: 'images' 키 없음). 잠깐 뒤 다시 시도
            print(f"[{label}] 이미지 서버 응답 형식 오류: {type(e).__name__}: {e}", file=sys.stderr)
            last = e
        if attempt < config.MAX_RETRY:
            time.sleep(max(config.RETRY_SECONDS * (attempt + 1), wait or 0))
    if isinstance(last, (KeyError, IndexError, TypeError, ValueError)):
        raise AIError(f"{label}: 이미지 서버가 올바른 결과를 주지 않았어요 (요청이 거절되었거나 서버 오류). 다시 시도해 주세요.") from last
    raise AIError(f"{label}: 서버가 바쁘거나 한도에 걸렸습니다. 잠시 후 다시 시도해 주세요.") from last


def _require_token():
    if not config.HF_TOKEN:
        raise FatalAIError("HF_TOKEN 이 없습니다. .env 파일에 HF_TOKEN=... 을 넣어 주세요.")


# ---------------------------------------------------------------- 1. 일기 → 시나리오 (LLM)
SYSTEM = """너는 일기를 4컷 웹툰 시나리오로 바꾸는 작가다. 반드시 아래 JSON 한 개만 출력한다(설명·마크다운 금지).
{"summary": "일기 한 줄 요약(한국어, 25자 안팎)",
 "emotion": "%s 중 하나",
 "outfit": "주인공이 하루 동안 한 옷차림·머리 모양·소품(영어, 예: 'wearing a gray hoodie and jeans, hair tied in a ponytail'). 일기에 있으면 그대로, 없으면 날씨·장소에 어울리는 평범한 옷 하나를 정해 모든 컷에 똑같이 쓴다(머리 모양은 일기에 언급이 없으면 적지 않는다)",
 "panels": [{"scene": "장면 묘사(영어, 1~2문장: 행동·장소·날씨·시간·소품·함께 있는 사람·음식 등 일기에 나온 구체적 시각 정보를 빠짐없이)",
             "shot": "close-up | medium shot | wide shot 중 하나",
             "expression": "주인공 표정과 몸짓(영어, 눈·눈썹·입 모양과 제스처를 구체적으로)",
             "outfit": "이 컷에서만 달라지는 착용품(영어). 전체 outfit 과 같거나 언급이 없으면 \"\"",
             "caption": "말풍선 대사(한국어, 20자 이내) 또는 빈 문자열",
             "narration": "컷 설명글(한국어, 30자 이내): 이 컷의 상황·묘사를 일기 문장에서 가져와 요약",
             "photo": 추가 사진 번호(정수) 또는 null}, ... 총 4개]}
규칙:
1. 기승전결로 4컷을 구성하고, 일기에 없는 사건은 지어내지 않는다. 주인공은 일기 쓴 사람이다.
   얼굴·체형 같은 타고난 외모는 쓰지 않는다(사진으로 정해짐). 하지만 일기에 적힌 옷·소품·헤어 변화는 반드시 outfit 에 옮긴다
   (예: 일기에 '후드티를 입고'가 있으면 outfit 은 'wearing a hoodie').
1-1. 먼저 일기에서 시각 정보(옷, 장소, 날씨, 시간대, 소품, 음식, 함께 있던 사람)를 모두 찾아내고,
   각 컷의 scene 과 outfit 에 해당 시점에 맞게 빠짐없이 반영한다. 일기에 있는 구체적인 정보를 일반적인 표현으로 바꾸거나 빼먹지 않는다.
2. 모든 컷에는 글이 반드시 있어야 한다. narration 은 모든 컷에 필수로, 일기에 적힌 내용만 요약해서 쓴다(지어내지 않음, 대사를 반복하지 않음).
   caption(말풍선 대사)은 일기에 사람이 실제로 한 말이 명시된 경우(따옴표 대사, '~라고 말했다' 등)에만 그 말을 짧게 옮겨 쓴다.
   그 밖에는 반드시 빈 문자열 ""로 둔다. 혼잣말·설명·감탄사를 지어내지 않는다.
3. expression 은 그 컷의 상황·분위기(대사가 있으면 대사)와 정확히 맞아야 한다. 주인공이 나오는 컷끼리 표정은 서로 겹치지 않게 뚜렷하게 다르게 쓴다
   (예: 'eyes wide open, eyebrows raised, mouth gaping in shock', 'eyes squeezed shut, big relieved grin, fist pump').
4. 인물이 잘 보이도록 shot 도 컷마다 다양하게 섞는다(감정이 큰 컷은 close-up).
5. [추가 사진]이 있으면 사진마다 서로 다른 컷 하나에 배정하고(photo 에 사진 번호), 이야기 순서에 맞는 컷을 고른다.
   사진 컷은 사진 속 음식·장소가 주인공이므로 사람이 나오지 않아도 되며 expression 은 ""로 둔다. 사진이 없는 컷은 photo 를 null 로 둔다.
   모든 컷에 주인공이 나올 필요는 없지만 주인공이 나오는 컷이 최소 1컷은 있어야 한다.
6. 말투: summary·narration·caption 은 담백하고 따뜻한 일기체로 쓴다(예: "버스를 놓쳐서 터덜터덜 걸었다"). 반말·존댓말을 섞지 않고, 과장된 유행어는 쓰지 않는다.
짧고 간결하게 쓴다.""" % ", ".join(config.EMOTIONS)


def _parse_json(text, n_extra=0):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("JSON 없음")
    data = json.loads(text[start:end + 1])
    panels = data["panels"][:4]
    if len(panels) != 4:
        raise ValueError("컷이 4개가 아님")
    emotion = data.get("emotion", "평온")
    emotion = emotion if emotion in config.EMOTIONS else "평온"
    shots = ("close-up", "medium shot", "wide shot")

    used = set()
    out = []
    for p in panels:
        photo = p.get("photo")
        photo = photo if isinstance(photo, int) and 1 <= photo <= n_extra and photo not in used else None
        if photo:
            used.add(photo)
        out.append({"scene": str(p["scene"]).strip(),
                    "shot": p.get("shot") if p.get("shot") in shots else "medium shot",
                    "expression": "" if photo else str(p.get("expression") or config.EMOTIONS[emotion]).strip(),
                    "outfit": "" if photo else str(p.get("outfit") or "").strip(),
                    "caption": str(p.get("caption") or "").strip(),
                    "narration": str(p.get("narration") or data["summary"]).strip(),
                    "photo": photo})
    for n in range(1, n_extra + 1):          # 모델이 빠뜨린 사진은 비어 있는 컷 중 뒤쪽부터 배정
        if n not in used:
            free = [p for p in out if not p["photo"]]
            if len(free) > 1:                # 주인공 컷이 최소 1컷은 남게
                free[-1].update(photo=n, expression="")
                used.add(n)
    return {"summary": str(data["summary"]).strip(), "emotion": emotion,
            "outfit": str(data.get("outfit") or "").strip(), "panels": out}


def trim_history(messages):
    """토큰 절약: 시스템 프롬프트와 첫 질문은 두고 최근 MAX_HISTORY 개 대화만 남긴다.
    잘려 나가는 오래된 대화는 AI 호출 없이 코드가 한 줄로 요약하고, 지난 답변은 앞부분만 남긴다."""
    head, rest = messages[:2], messages[2:]
    dropped, rest = rest[:-config.MAX_HISTORY], rest[-config.MAX_HISTORY:]
    rest = [dict(m, content=m["content"][:config.OLD_ANSWER_CHARS] + "…")
            if m["role"] == "assistant" and len(m["content"]) > config.OLD_ANSWER_CHARS else m for m in rest]
    if dropped:
        head = head + [{"role": "user", "content": f"(앞선 시도 {len(dropped)}개는 토큰 절약을 위해 생략했다.)"}]
    return head + rest


def _chat(client, model, messages):
    res = _call(lambda: client.chat.completions.create(
        model=model, messages=messages, max_tokens=config.MAX_TOKENS, temperature=0.7), "시나리오 생성")
    return res.choices[0].message.content or ""


def _scenario_with(client, model, base_messages, n_extra):
    """한 모델로 시나리오를 받는다. 형식이 깨지거나 표정이 너무 비슷하면, 이전 답과 지적 사항을 이어 보내 다시 요청한다
    (대화가 길어지지 않게 trim_history 로 제한). 끝까지 안 되면 표정이 겹친 결과라도 돌려주고, 형식이 깨졌으면 None."""
    messages, fallback = list(base_messages), None
    for _ in range(3):
        text = _chat(client, model, messages)
        try:
            data = _parse_json(text, n_extra)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            problem = "JSON 형식이 맞지 않아. 설명 없이 JSON 한 개만 다시 출력해줘."
        else:
            faces = [p["expression"].lower() for p in data["panels"] if not p["photo"]]
            if len(set(faces)) >= min(3, len(faces)):
                return data
            fallback = data
            problem = "주인공이 나오는 컷의 표정이 서로 너무 비슷해. 컷마다 뚜렷하게 다른 표정으로 JSON 을 다시 써줘."
        messages = trim_history(messages + [{"role": "assistant", "content": text},
                                            {"role": "user", "content": problem}])
    return fallback


def make_scenario(diary_text, extra_labels=()):
    """일기(+ 음식·장소 사진 설명)를 4컷 시나리오로. extra_labels: 추가 사진마다 사용자가 쓴 짧은 설명.
    기본 LLM 이 한도 소진·오류로 막히면 LLM_MODEL_FALLBACK 으로 넘어간다."""
    _require_token()
    client = InferenceClient(api_key=config.HF_TOKEN)
    user = diary_text[:config.MAX_DIARY_CHARS]
    if extra_labels:
        user += "\n\n[추가 사진]\n" + "\n".join(f"{i}번: {lb or '(설명 없음, 일기 내용으로 추측)'}"
                                                for i, lb in enumerate(extra_labels, 1))
    base = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    models = [config.LLM_MODEL] + ([config.LLM_MODEL_FALLBACK] if config.LLM_MODEL_FALLBACK not in ("", config.LLM_MODEL) else [])
    error = None
    for model in models:
        try:
            data = _scenario_with(client, model, base, len(extra_labels))
        except FatalAIError:
            raise
        except AIError as e:          # 한도 소진·서버 오류 → 대체 모델로
            error = e
            continue
        if data:
            return data
    if error:
        raise error
    raise AIError("시나리오 형식을 만들지 못했습니다. 일기를 조금 더 자세히 써서 다시 시도해 주세요.")


# ---------------------------------------------------------------- 2. 사진 → 캐릭터 → 컷·스티커 (이미지 편집)
def _png_bytes(img):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def edit_image(source, prompt):
    """source 이미지를 prompt 대로 바꾼다. 기본 모델이 안 되면 대체 모델로 시도."""
    _require_token()
    client = InferenceClient(provider=config.EDIT_PROVIDER, api_key=config.HF_TOKEN)
    data = _png_bytes(source)
    models = [m for m in (config.EDIT_MODEL, config.EDIT_MODEL_FALLBACK) if m]
    error = None
    for model in models:
        try:
            return _call(lambda: client.image_to_image(data, prompt=prompt, model=model), "이미지 생성")
        except FatalAIError:
            raise
        except AIError as e:
            error = e
    raise error


def make_character(photo, style):
    """사진을 고른 느낌(style: 영어 설명)의 캐릭터로. 표정은 중립이라 컷마다 바꾸기 쉽다."""
    prompt = (f"Turn this photo into a character illustration in this style: {style}. Bust-up, facing the viewer, "
              "calm friendly neutral expression, plain white background. "
              "Keep the face, hairstyle, glasses and outfit recognizable.")
    return edit_image(photo, prompt)


def _outfit_clause(outfit):
    """얼굴(이목구비)만 참고 이미지와 같게 두고, 머리 모양·옷·소품·표정·자세·배경은 일기 내용을 따르게 한다."""
    clause = ("Keep ONLY the face (facial features and identity) identical to the reference image. Hairstyle, clothing, "
              "accessories, expression, pose, props and background must follow this description, NOT the reference image "
              "(if the description does not mention the hair, keep it similar to the reference so the character stays recognizable).")
    if outfit:
        return f"{clause} The character is {outfit}."
    return f"{clause} Dress the character in everyday clothes that fit the scene and weather."


def make_panel(character, scene, shot, expression, style, outfit=""):
    """같은 주인공이 장면·구도·표정·옷을 바꿔 나오는 컷 한 장."""
    prompt = (f"Draw this exact same character in a new scene: {scene}. {_outfit_clause(outfit)} "
              f"Camera: {shot}. The character's facial expression and body language must clearly change to: "
              f"{expression} (do not copy the expression of the reference image). Style: {style}. "
              "Show every detail of the scene description. "
              "Full panel illustration with a background. No text, no speech bubbles.")
    return edit_image(character, prompt)


def make_sticker(character, emotion, style, outfit=""):
    look = config.EMOTIONS[emotion]
    prompt = (f"Draw this exact same character as a cute chibi sticker, {look}. {_outfit_clause(outfit)} "
              f"Style: {style}, thick outline, "
              "centered, on a plain pure white background with nothing else. No text.")
    try:
        return edit_image(character, prompt)
    except (FatalAIError, QuotaError):
        raise
    except AIError:      # 프롬프트가 길어 거절됐을 수 있으니 짧은 프롬프트로 한 번 더
        simple = (f"Make this character a cute chibi sticker, {look}, centered on a plain white background. "
                  "No text.")
        return edit_image(character, simple)


def make_photo_panel(photo, style):
    """음식·장소 사진을 고른 느낌의 그림 컷으로 바꾼다 (사람을 추가하지 않음)."""
    prompt = (f"Redraw this photo as an illustration in this style: {style}. Keep the main subject, its colors and "
              "composition recognizable, like a clean webtoon insert panel. Do not add any people. No text.")
    return edit_image(photo, prompt)

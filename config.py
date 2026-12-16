"""설정 모음 — 모델 이름·상한값은 .env 로 바꿀 수 있다 (코드 수정 불필요)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()   # 이 폴더에서 위로 올라가며 .env 를 찾음

BASE = Path(__file__).parent
DATA = BASE / "data"           # 일기 DB·결과 이미지 (개인 정보라 git 에 올리지 않음)
IMG_DIR = DATA / "images"
DB_PATH = DATA / "diary.db"
FONT_DIR = BASE / "fonts"
PROFILE_DIR = DATA / "profile"                  # 내 사진·캐릭터·스타일 (한 번 만들면 계속 재사용)
PHOTO_PATH = PROFILE_DIR / "photo.png"
CHARACTER_PATH = PROFILE_DIR / "character.png"
PROFILE_JSON = PROFILE_DIR / "profile.json"

HF_TOKEN = os.getenv("HF_TOKEN")

# ---- 모델 (수업 예제와 같은 호출 방식. 이름은 .env 로 교체 가능)
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-ai/DeepSeek-V3.2")
LLM_MODEL_FALLBACK = os.getenv("LLM_MODEL_FALLBACK", "meta-llama/Llama-3.3-70B-Instruct")   # 시나리오 LLM 이 한도·오류로 막힐 때 대신 쓸 모델
EDIT_MODEL = os.getenv("EDIT_MODEL", "Qwen/Qwen-Image-Edit-2511")   # 사진 → 캐릭터, 컷, 스티커
EDIT_MODEL_FALLBACK = os.getenv("EDIT_MODEL_FALLBACK", "black-forest-labs/FLUX.2-dev")                      # 위 모델이 막힐 때 대신 쓸 모델(선택)
EDIT_PROVIDER = os.getenv("EDIT_PROVIDER", "fal-ai")                            # 이미지 편집을 돌리는 제공자

# ---- 토큰·요청 절약
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "1500"))   # 시나리오 JSON 1회 출력 상한
MAX_EXTRA_PHOTOS = 3                                 # 음식·장소 사진 최대 장수 (주인공이 나오는 컷이 1컷은 남도록)
MAX_HISTORY = 2                                      # 시나리오 재시도 때 첫 질문 뒤에 남길 최근 대화 수 (넘으면 오래된 것은 한 줄 요약)
OLD_ANSWER_CHARS = 600                               # 지난 답변을 다시 보낼 때 남기는 글자 수
MAX_DIARY_CHARS = 1500                               # 일기가 너무 길면 앞부분만 사용
MAX_WORKERS = int(os.getenv("MAX_WORKERS", "3"))     # 컷 이미지 동시 요청 수 (한도 오류가 나면 1~2로)
MAX_RETRY = 2
RETRY_SECONDS = 3
MAX_AUTO_WAIT = 30        # 429 인데 이 초 이하로 풀리면(분당 제한) 기다렸다 재시도, 더 오래 걸리면 한도 소진으로 보고 대체 모델로 넘어감

# ---- 사진 검사
MAX_PHOTO_MB = 10
MAX_PHOTO_SIDE = 1024        # 업로드 사진은 긴 변을 이 크기로 줄여 전송 (속도·비용 절약)

# ---- 기분 목록 (시나리오 JSON 의 emotion 은 이 중 하나) → 스티커 표정 설명
EMOTIONS = {
    "기쁨": "laughing happily with sparkling eyes",
    "설렘": "blushing with heart-shaped eyes",
    "평온": "smiling calmly with closed eyes",
    "뿌듯": "proud smile with thumbs up",
    "피곤": "exhausted, half-closed eyes, drooping",
    "슬픔": "crying with big teardrops",
    "화남": "angry face with steam puffing out",
    "불안": "nervous with sweat drops and wobbly mouth",
}

# ---- 그림 느낌 선택지 (처음 캐릭터를 만들 때 고르고, 이후 모든 컷·스티커에 같은 느낌이 적용됨)
# (키, 화면에 보이는 이름, 쉬운 설명, 모델에 보내는 영어 설명)
STYLE_OPTIONS = {
    "technique": {"title": "🎨 스타일 · 기법", "options": [
        ("webtoon", "웹툰 선화", "또렷한 선과 만화 컷 느낌",
         "Korean webtoon style with crisp clean line art and cel shading"),
        ("watercolor", "수채화 일러스트", "물감이 번진 듯 부드러운 그림",
         "soft watercolor illustration with delicate ink outlines and gentle color washes"),
        ("3d", "3D 애니메이션", "영화 속 캐릭터 같은 입체감",
         "3D animated movie character style with stylized proportions and smooth shading"),
    ]},
    "texture": {"title": "🧶 질감 · 표면", "options": [
        ("flat", "매끈한 플랫", "깔끔하고 균일한 색면",
         "smooth clean flat surfaces with no visible grain"),
        ("paper", "종이 결 + 연필", "종이 위에 손으로 그린 느낌",
         "visible paper grain and pencil texture, hand-drawn feel"),
        ("clay", "말랑한 클레이", "손으로 빚은 듯 포근한 질감",
         "soft handmade clay and felt-like surfaces, tactile and cozy"),
    ]},
    "light": {"title": "💡 빛 · 색감", "options": [
        ("pastel", "따뜻한 파스텔", "포근하고 화사한 색",
         "warm soft pastel palette with gentle daylight"),
        ("pop", "선명한 팝 컬러", "쨍하고 에너지 넘치는 색",
         "vivid saturated pop colors with bright high-key lighting"),
        ("cinema", "차분한 시네마틱", "영화처럼 은은한 노을빛",
         "moody cinematic muted colors with soft golden-hour rim lighting"),
    ]},
}
DEFAULT_STYLE = {g: spec["options"][0][0] for g, spec in STYLE_OPTIONS.items()}


def _find(group, key):
    options = STYLE_OPTIONS[group]["options"]
    return next((o for o in options if o[0] == key), options[0])


def style_text(sel):
    """선택(키)을 모델용 영어 한 문장으로."""
    return ", ".join(_find(g, sel.get(g))[3] for g in STYLE_OPTIONS)


def style_labels(sel):
    """선택(키)을 화면용 한글 이름으로. 예: '웹툰 선화 · 매끈한 플랫 · 따뜻한 파스텔'"""
    return " · ".join(_find(g, sel.get(g))[1] for g in STYLE_OPTIONS)


FONT_CANDIDATES = [
    os.getenv("FONT_PATH", ""),
    *[str(p) for p in sorted(FONT_DIR.glob("*.[to]tf"))],
    "C:/Windows/Fonts/malgun.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
]

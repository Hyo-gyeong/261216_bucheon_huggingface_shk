"""네컷일기 — 내 사진으로 주인공을 만들고, 일기를 4컷 웹툰 + 기분 스티커로 바꿔 저장하는 서비스.
실행: streamlit run app.py
"""
import io
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

import streamlit as st
from PIL import Image, ImageOps

import ai
import compose
import config
import storage

st.set_page_config(page_title="네컷일기", page_icon="🎨", layout="wide")

# 화면 폭의 75% 만 쓰고 가운데에 둔다 (모니터가 커도 너무 퍼지지 않게)
st.markdown("""
<style>
.block-container, [data-testid="stMainBlockContainer"] {
    max-width: 75vw !important;
    margin-left: auto !important;
    margin-right: auto !important;
}
</style>
""", unsafe_allow_html=True)        


# ---------------------------------------------------------------- 사진 검사
def load_photo(uploaded):
    """업로드 사진을 검사하고 긴 변을 줄인다. 문제가 있으면 (None, 안내 문구)."""
    if uploaded.size > config.MAX_PHOTO_MB * 1024 * 1024:
        return None, f"사진은 {config.MAX_PHOTO_MB}MB 이하만 올릴 수 있어요."
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(uploaded.getvalue()))).convert("RGB")
    except Exception:
        return None, "이미지를 읽을 수 없어요. JPG/PNG 사진을 올려 주세요 (HEIC 는 미지원)."
    img.thumbnail((config.MAX_PHOTO_SIDE, config.MAX_PHOTO_SIDE))
    return img, None


def png_bytes(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- 내 캐릭터 (처음 한 번 만들고 계속 재사용)
def style_picker(current, key):
    """스타일/질감/빛·색감을 각각 3가지 중에서 고른다. 선택은 {'technique': 키, ...}."""
    selected = {}
    cols = st.columns(len(config.STYLE_OPTIONS))
    for col, (group, spec) in zip(cols, config.STYLE_OPTIONS.items()):
        keys = [o[0] for o in spec["options"]]
        names = {o[0]: f"{o[1]}\n\n{o[2]}" for o in spec["options"]}
        with col:
            selected[group] = st.radio(spec["title"], keys, format_func=names.get,
                                       index=keys.index(current.get(group, keys[0])), key=f"{key}_{group}")
    return selected


def character_editor(profile):
    """프로필이 없으면 처음 만들기, 있으면 수정(사진 교체·느낌 변경)."""
    editing = profile is not None
    key = "edit" if editing else "new"

    if editing:
        st.caption("저장된 사진을 그대로 쓰고 느낌만 바꿔도 되고, 새 사진을 올려도 돼요.")
    new_file = st.file_uploader("정면에 가까운 얼굴 사진 (JPG/PNG)" if not editing else "사진 바꾸기 (선택)",
                                type=["jpg", "jpeg", "png"], key=f"upload_{key}")
    photo = profile["photo"] if editing else None
    if new_file is not None:
        photo, problem = load_photo(new_file)
        if problem:
            st.error(problem)
            return
    if photo is None:
        st.warning("사진을 올려야 시작할 수 있어요.")
        return

    st.markdown("**어떤 느낌으로 그릴까요?** 항목마다 하나씩 골라요.")
    style = style_picker(profile["style"] if editing else config.DEFAULT_STYLE, key)

    if st.button("캐릭터 만들기" if not editing else "이 느낌으로 다시 만들기", key=f"make_{key}"):
        with st.spinner("사진을 캐릭터로 바꾸는 중..."):
            try:
                character = ai.make_character(photo, config.style_text(style))
            except ai.AIError as e:
                st.error(str(e))
                return
        st.session_state["draft"] = {"photo": photo, "character": character, "style": style}

    draft = st.session_state.get("draft")
    if draft:
        left, right = st.columns(2)
        left.image(draft["photo"], caption="내 사진", width="stretch")
        right.image(draft["character"], caption=config.style_labels(draft["style"]), width="stretch")
        if st.button("✅ 이 캐릭터로 저장", type="primary", key=f"save_{key}"):
            storage.save_profile(draft["photo"], draft["character"], draft["style"])
            st.session_state["profile"] = storage.load_profile()
            st.session_state.pop("draft", None)
            st.session_state.pop("result", None)
            st.rerun()

    if editing and st.button("🗑 내 사진·캐릭터 지우고 처음부터", key="reset_profile"):
        storage.delete_profile()
        st.session_state.pop("profile", None)
        st.session_state.pop("draft", None)
        st.rerun()


# ---------------------------------------------------------------- 만화 생성
def build_comic(profile, diary_text, day, status, extras=()):
    """시나리오 → (컷 4장 + 스티커) 동시 생성 → 합성 → 저장. 진행 상황은 status 에 표시.
    extras: [(사진, 설명)] 음식·장소 사진. 배정된 컷은 사진을 고른 느낌으로 그린다(사람 없이)."""
    character, style = profile["character"], config.style_text(profile["style"])

    status.write("① 일기를 4컷 시나리오로 정리하는 중... (장면·표정·대사)")
    scenario = ai.make_scenario(diary_text, [label for _, label in extras])
    scenario["style"] = config.style_labels(profile["style"])

    status.write(f"② 컷 4장과 '{scenario['emotion']}' 스티커를 그리는 중... (1~3분 걸릴 수 있어요)")
    jobs = {}
    with ThreadPoolExecutor(max_workers=config.MAX_WORKERS) as pool:
        for i, p in enumerate(scenario["panels"]):
            if p["photo"]:       # 음식·장소 사진 컷
                job = pool.submit(ai.make_photo_panel, extras[p["photo"] - 1][0], style)
            else:                # 주인공이 나오는 컷
                outfit = p["outfit"] or scenario["outfit"]       # 일기에 적힌 옷·소품을 모든 주인공 컷에 반영
                job = pool.submit(ai.make_panel, character, p["scene"], p["shot"], p["expression"], style, outfit)
            jobs[job] = ("panel", i)
        jobs[pool.submit(ai.make_sticker, character, scenario["emotion"], style, scenario["outfit"])] = ("sticker", 0)
        panels, sticker, sticker_error = [None] * 4, None, None
        for fut in as_completed(jobs):
            kind, i = jobs[fut]
            try:
                result = fut.result()
            except ai.FatalAIError:
                raise
            except ai.AIError as e:
                if kind == "panel":
                    raise
                sticker_error = e          # 스티커 실패는 만화를 막지 않음
                continue
            if kind == "panel":
                panels[i] = result
            else:
                sticker = compose.remove_white_bg(result)
            status.write(f"   - {'컷 ' + str(i + 1) if kind == 'panel' else '스티커'} 완료")

    status.write("③ 한 장으로 합치고 저장하는 중...")
    webtoon = compose.compose_webtoon(panels, [p["caption"] for p in scenario["panels"]],
                                      scenario["summary"], day, sticker,
                                      narrations=[p["narration"] for p in scenario["panels"]])
    entry_id = storage.save_entry(day.isoformat() if isinstance(day, date) else str(day),
                                  diary_text, scenario, webtoon, sticker, photos=extras)
    return {"id": entry_id, "scenario": scenario, "webtoon": webtoon, "sticker": sticker,
            "sticker_error": sticker_error}


# ---------------------------------------------------------------- 화면
st.title("🎨 네컷일기")
st.caption("내 사진으로 주인공을 만들고, 오늘 일기를 4컷 웹툰과 기분 스티커로 남겨요.")

if "profile" not in st.session_state:
    st.session_state["profile"] = storage.load_profile()      # 이전에 만든 캐릭터가 있으면 바로 불러옴
profile = st.session_state["profile"]

tab_new, tab_past = st.tabs(["✏️ 오늘 일기", "📚 지난 일기"])

with tab_new:
    if profile is None:
        st.subheader("1. 내 캐릭터 만들기 (처음 한 번만)")
        st.info("얼굴이 나온 사진 1장이 필요해요. 사진은 캐릭터를 만들 때 Hugging Face 이미지 모델로 전송되고, "
                "이 PC의 `data/` 폴더에만 저장돼요(깃허브에는 올라가지 않아요). 한 번 만들면 다음부터는 다시 올릴 필요가 없어요.")
        character_editor(None)
        st.stop()

    # 저장된 캐릭터 요약 + 수정
    col_img, col_txt = st.columns([1, 3])
    col_img.image(profile["character"], width="stretch")
    col_txt.markdown(f"**내 캐릭터**  \n{config.style_labels(profile['style'])}")
    with col_txt.expander("✏️ 캐릭터 수정하기 (사진·느낌 바꾸기)"):
        character_editor(profile)

    # 화면 가로 2분할: 왼쪽 = 일기·사진 입력, 오른쪽 = 4컷 만화
    left, right = st.columns(2, gap="large")

    with left:
        st.subheader("오늘 일기")
        day = st.date_input("날짜", value=date.today())
        diary_text = st.text_area("오늘 있었던 일을 자유롭게 적어 주세요", height=380,
                                  placeholder="예) 아침에 늦잠을 자서 회색 후드티를 입고 뛰어갔는데 버스를 눈앞에서 놓쳤다...\n"
                                              "입은 옷, 간 곳, 날씨, 먹은 것, 한 말을 구체적으로 쓸수록 만화에 잘 반영돼요.",
                                  max_chars=config.MAX_DIARY_CHARS)
        st.caption(f"{len(diary_text.strip())} / {config.MAX_DIARY_CHARS}자")

        extra_files = st.file_uploader(
            f"🍱 오늘 먹은 음식·다녀온 곳 사진 (선택, 최대 {config.MAX_EXTRA_PHOTOS}장)",
            type=["jpg", "jpeg", "png"], accept_multiple_files=True, key="extras")
        extras = []
        if len(extra_files) > config.MAX_EXTRA_PHOTOS:
            st.warning(f"사진은 {config.MAX_EXTRA_PHOTOS}장까지만 쓰고 나머지는 빼요.")
        for i, f in enumerate(extra_files[:config.MAX_EXTRA_PHOTOS], 1):
            img, problem = load_photo(f)
            if problem:
                st.error(f"{f.name}: {problem}")
                continue
            c1, c2 = st.columns([1, 3])
            c1.image(img, width="stretch")
            label = c2.text_input(f"{i}번 사진 설명 (선택)", key=f"extra_label_{f.name}_{f.size}",
                                  placeholder="예) 점심에 먹은 돈까스 / 한강 공원")
            extras.append((img, label.strip()))
        if extras:
            st.caption("이 사진은 해당 컷을 그릴 때 쓰고, 지난 일기에서 다시 볼 수 있게 이 PC의 `data/`에 저장돼요(깃허브에는 올라가지 않아요). 사진이 들어가는 컷에는 사람이 나오지 않아요.")

        go = st.button("🎬 웹툰 만들기", type="primary", disabled=len(diary_text.strip()) < 10)
        if len(diary_text.strip()) < 10:
            st.caption("일기를 10자 이상 적으면 버튼이 켜져요.")

    with right:
        st.subheader("4컷 만화")
        if go:
            with st.status("웹툰을 만드는 중...", expanded=True) as status:
                try:
                    st.session_state["result"] = build_comic(profile, diary_text.strip(), day, status, extras)
                    status.update(label="완성!", state="complete")
                except ai.AIError as e:
                    status.update(label="실패", state="error")
                    st.error(str(e))
                except Exception as e:      # 예상 못 한 오류도 화면이 죽지 않게 안내
                    status.update(label="실패", state="error")
                    st.error(f"예상하지 못한 오류가 났어요: {type(e).__name__}: {e}")

        result = st.session_state.get("result")
        if result:
            st.success(f"저장했어요! 오늘의 기분: **{result['scenario']['emotion']}** — {result['scenario']['summary']}")
            st.image(result["webtoon"], width="stretch")
            if result["sticker_error"]:
                st.warning("기분 스티커는 만들지 못했어요 (만화는 정상 저장됨).")
            elif result["sticker"] is not None:
                st.image(result["sticker"], caption="오늘의 기분 스티커", width=180)
            st.download_button("웹툰 PNG 받기", png_bytes(result["webtoon"]),
                               file_name=f"webtoon_{result['scenario'].get('summary', 'diary')}.png", mime="image/png")
        elif not go:
            st.info("왼쪽에 일기를 쓰고 '웹툰 만들기'를 누르면 여기에 4컷 만화가 나타나요.")

with tab_past:
    entries = storage.list_entries()
    if not entries:
        st.write("아직 저장된 일기가 없어요.")
    for n, e in enumerate(entries):
        with st.expander(f"{e['day']} · {e['emotion']} · {e['summary']}", expanded=(n == 0)):
            col_comic, col_diary = st.columns(2, gap="large")      # 왼쪽 = 4컷 만화, 오른쪽 = 일기
            with col_comic:
                if e["webtoon_path"] and Path(e["webtoon_path"]).exists():
                    st.image(e["webtoon_path"], width="stretch")
                else:
                    st.caption("저장된 만화 이미지를 찾을 수 없어요.")
                photos = [x for x in storage.parse_photos(e.get("photos")) if Path(x["path"]).exists()]
                if photos:       # 4컷 만화 아래에 접었다 펼 수 있는 첨부 사진
                    with st.expander(f"📎 첨부한 사진 ({len(photos)}장)", expanded=False):
                        for n, ph in enumerate(photos, 1):
                            pc1, pc2 = st.columns([2, 1])
                            pc1.image(ph["path"], caption=ph["label"] or f"사진 {n}", width="stretch")
                            pc2.download_button("⬇ 다운로드", Path(ph["path"]).read_bytes(),
                                                file_name=f"{e['day']}_사진{n}.jpg", mime="image/jpeg",
                                                key=f"dlphoto{e['id']}_{n}")
            with col_diary:
                st.markdown(f"**{e['day']}** · 기분 **{e['emotion']}**")
                st.markdown(f"_{e['summary']}_")
                st.write(e["text"])
                if st.button("삭제", key=f"del{e['id']}"):
                    storage.delete_entry(e["id"])
                    st.rerun()

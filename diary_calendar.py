"""지난 일기 화면 — 귀엽고 동글동글한 파스텔 달력 + 일기 검색.
달력을 넘기며 날짜를 누르면 그날 쓴 일기(왼쪽 4컷 만화 · 오른쪽 일기)가 달력 아래에 나오고,
검색창에 일기 내용이나 날짜를 입력하면 달력 대신 검색 결과가 나온다."""
import calendar
import re
from collections import defaultdict
from datetime import date

import streamlit as st

WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"]          # 달력은 일요일부터 시작
WEEKDAYS_FULL = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]   # date.weekday() 순서

# 기분 → 파스텔 배경색 (이모지 없이 색으로만 구분, 단정하게 채도를 낮춘 단색)
EMOTION_COLOR = {
    "기쁨": "#FCF0B8",   # 버터
    "설렘": "#F9D9E6",   # 핑크
    "평온": "#D8EFE3",   # 민트
    "뿌듯": "#DCE6F7",   # 페리윙클
    "피곤": "#E5DEF5",   # 라벤더
    "슬픔": "#D3E8F7",   # 하늘
    "화남": "#F8DAD2",   # 피치
    "불안": "#F8E5CC",   # 살구
}
DEFAULT_BG = "#FFFFFF"
SUN_COLOR, SAT_COLOR, DAY_COLOR = "#E08CA3", "#7FA3DB", "#6F6785"
SELECT_BORDER = "#9D8BD6"
TODAY_BORDER = "#F2B8CD"
LINE = "#ECE6F7"          # 가는 테두리색

BASE_CSS = f"""
<style>
/* 검색창과 달력은 같은 폭(이전 달력 폭의 80%)으로 가운데 정렬 */
.st-key-cal_card, .st-key-cal_search {{ max-width: 80%; margin-left: auto; margin-right: auto; }}
.st-key-cal_card {{
    background: #FAF8FF; border: 2px solid {LINE};
    border-radius: 32px; padding: 1.1rem 1.3rem 1.4rem;
}}
.st-key-cal_search [data-baseweb="input"], .st-key-cal_search [data-baseweb="base-input"] {{ background: transparent !important; border: none !important; }}
.st-key-cal_search input {{ border-radius: 999px !important; border: 2px solid {LINE} !important; background:#FFFFFF !important; padding-left: 1.2rem !important; }}
.st-key-cal_head {{ margin-top: .5rem; margin-bottom: 1.1rem; }}   /* 요일과 날짜 사이 간격 */
.cal-title {{ text-align:center; font-size:1.85rem; font-weight:800; color:#6F5FA0; padding-top:.15rem; }}
.cal-dow {{ text-align:center; font-weight:800; font-size:.95rem; padding:.28rem 0; border-radius:999px; background:#F1ECFA; color:#7C70A0; }}
.cal-dow.sun {{ color:{SUN_COLOR}; }} .cal-dow.sat {{ color:{SAT_COLOR}; }}
.cal-legend {{ display:flex; flex-wrap:wrap; justify-content:center; gap:.45rem; margin-top:.9rem; }}
.cal-legend span {{ padding:.18rem .8rem; border-radius:999px; font-size:.85rem; font-weight:700; color:#6F6785; }}
[class*="st-key-nav_"] button, [class*="st-key-day_"] button {{
    border-radius: 999px !important; border: 2px solid {LINE} !important; box-shadow: none !important;
    transition: transform .12s, background .12s; font-weight: 700;
}}
[class*="st-key-nav_"] button {{ background:#FFFFFF !important; color:#6F5FA0 !important; }}
[class*="st-key-day_"] button {{ min-height: 4.1rem; border-radius: 24px !important; line-height:1.25; }}
[class*="st-key-day_"] button p {{ font-size: 1.3rem !important; font-weight: 800 !important; }}
[class*="st-key-nav_"] button p {{ font-size: 1.1rem !important; font-weight: 800 !important; }}
[class*="st-key-nav_"] button:hover, [class*="st-key-day_"] button:hover {{ transform: translateY(-2px); }}
.cal-selected {{ text-align:center; margin: 1.1rem 0 .6rem; padding:.7rem 1rem; border-radius:999px;
    background:#F1ECFA; color:#5F4E8C; font-size:1.2rem; font-weight:800; }}
.cal-empty {{ text-align:center; padding:1.5rem; border-radius:28px; background:#FAF8FF; border:2px solid {LINE}; color:#9A92B0; font-weight:700; }}
</style>
"""


# ---------------------------------------------------------------- 검색
def date_matches(day_iso, token):
    """'2026-12', '12월', '16일', '12/16', '2026년 12월 16일'(공백으로 나뉜 조각), '수요일' 같은 날짜 표현이 이 일기 날짜와 맞는지."""
    y, m, d = (int(x) for x in day_iso.split("-"))
    if token in day_iso:                                   # 2026-12, 12-16 처럼 그대로 들어 있는 경우
        return True
    if token.endswith("요일"):
        return token == WEEKDAYS_FULL[date(y, m, d).weekday()]
    nums = [int(n) for n in re.findall(r"\d+", token)]
    if not nums or len(nums) > 3:
        return False
    unit = token[-1] if token[-1] in "년월일" else ""
    if len(nums) == 3:
        return (nums[0], nums[1], nums[2]) == (y, m, d)
    if len(nums) == 2:
        return (nums[0], nums[1]) == (y, m) if nums[0] > 31 else (nums[0], nums[1]) == (m, d)
    n = nums[0]
    if unit == "년" or n > 31:
        return n == y
    if unit == "월":
        return n == m
    if unit == "일":
        return n == d
    return n in (m, d)                                      # 단위가 없으면 월이나 일 어느 쪽이든


def search_entries(entries, query):
    """공백으로 나눈 검색어가 모두 (일기 내용·제목·사진 설명 또는 날짜) 에 맞는 일기만."""
    tokens = query.split()
    hits = []
    for e in entries:
        hay = " ".join([e["text"] or "", e["summary"] or "", e["emotion"] or "", e.get("photos") or ""]).lower()
        if all(t.lower() in hay or date_matches(e["day"], t) for t in tokens):
            hits.append(e)
    return hits, tokens


def snippet(text, tokens, around=28):
    """검색어가 들어 있는 부분을 굵게 표시한 짧은 미리보기 (검색어가 날짜뿐이면 앞부분)."""
    flat = (text or "").replace("\n", " ")
    low = flat.lower()
    for t in tokens:
        i = low.find(t.lower())
        if i >= 0:
            s, e = max(0, i - around), min(len(flat), i + len(t) + around * 2)
            return (("…" if s else "") + flat[s:i] + "**" + flat[i:i + len(t)] + "**" + flat[i + len(t):e]
                    + ("…" if e < len(flat) else ""))
    return flat[:70] + ("…" if len(flat) > 70 else "")


# ---------------------------------------------------------------- 달력 상태
def _day_css(d, emotions, selected, today, count=0):
    """날짜 한 칸의 색: 일기가 있으면 그날 기분의 파스텔색, 없으면 연한 분홍. 선택·오늘 표시."""
    colors = [EMOTION_COLOR[e] for e in emotions if e in EMOTION_COLOR]
    if len(colors) >= 2:      # 같은 날 서로 다른 감정의 일기가 여럿이면 그 감정 색들의 그라데이션
        bg = f"linear-gradient(135deg, {', '.join(colors)})"
    else:
        bg = colors[0] if colors else DEFAULT_BG
    color = SUN_COLOR if d.weekday() == 6 else SAT_COLOR if d.weekday() == 5 else DAY_COLOR
    border = f"2.5px solid {SELECT_BORDER}" if selected else f"2.5px solid {TODAY_BORDER}" if today else f"2px solid {LINE}"
    css = (f".st-key-day_{d.isoformat()} button {{ background:{bg} !important; color:{color} !important; "
           f"border:{border} !important; position: relative; }}")
    if count > 1:      # 같은 날 일기가 여러 편이면 오른쪽 위에 작은 동그라미로 편수 표시 (날짜 글자는 그대로)
        css += (f"\n.st-key-day_{d.isoformat()} button::after {{ content:'{count}'; position:absolute; top:6px; right:10px; "
                f"min-width:1.25rem; height:1.25rem; padding:0 .25rem; border-radius:999px; background:{SELECT_BORDER}; color:#FFFFFF; "
                f"font-size:.72rem; font-weight:800; display:flex; align-items:center; justify-content:center; }}")
    return css


def _go_month(delta):
    y, m = st.session_state["cal_year"], st.session_state["cal_month"] + delta
    st.session_state["cal_year"], st.session_state["cal_month"] = y + (m - 1) // 12, (m - 1) % 12 + 1


def _go_today():
    t = date.today()
    st.session_state.update(cal_year=t.year, cal_month=t.month, cal_selected=t.isoformat())


def _select(iso):
    st.session_state["cal_selected"] = iso


def _goto(iso):
    """검색 결과에서 '달력에서 보기': 그 날짜의 달로 이동하고 검색어를 지운다."""
    d = date.fromisoformat(iso)
    st.session_state.update(cal_year=d.year, cal_month=d.month, cal_selected=iso, diary_search="")


# ---------------------------------------------------------------- 화면
def _render_results(entries, query, render_entry):
    hits, tokens = search_entries(entries, query)
    st.markdown(f"<div class='cal-selected'>검색 결과 {len(hits)}건</div>", unsafe_allow_html=True)
    if not hits:
        st.markdown("<div class='cal-empty'>맞는 일기가 없어요. 다른 말로 찾아볼까요?</div>", unsafe_allow_html=True)
        return
    for e in hits:
        d = date.fromisoformat(e["day"])
        st.caption(snippet(e["text"], tokens))
        with st.expander(f"{e['day']} {WEEKDAYS_FULL[d.weekday()]} · {e['emotion']} · {e['summary']}"):
            st.button("달력에서 보기", key=f"goto_{e['id']}", on_click=_goto, args=(e["day"],))
            render_entry(e)


def render(entries, render_entry):
    """entries: storage.list_entries() 결과, render_entry(e): 일기 한 편을 그리는 함수."""
    st.markdown(BASE_CSS, unsafe_allow_html=True)

    with st.container(key="cal_search"):
        query = st.text_input("일기 검색", key="diary_search", label_visibility="collapsed",
                              placeholder="일기 내용이나 날짜로 검색  (예: 곱창, 2026-12, 12월 16일, 수요일)")
    if query.strip():
        _render_results(entries, query.strip(), render_entry)
        return

    by_day = defaultdict(list)
    for e in entries:
        by_day[e["day"]].append(e)

    if "cal_year" not in st.session_state:       # 처음에는 가장 최근 일기가 있는 달·날짜를 보여 줌
        start = date.fromisoformat(entries[0]["day"]) if entries else date.today()
        st.session_state.update(cal_year=start.year, cal_month=start.month, cal_selected=start.isoformat())
    year, month = st.session_state["cal_year"], st.session_state["cal_month"]
    selected = st.session_state["cal_selected"]
    today = date.today()

    weeks = calendar.Calendar(firstweekday=6).monthdayscalendar(year, month)
    css = []
    for week in weeks:
        for dn in week:
            if dn:
                d = date(year, month, dn)
                latest = by_day.get(d.isoformat())
                emotions = list(dict.fromkeys(e["emotion"] for e in latest)) if latest else []   # 겹치지 않는 감정, 최신 순
                css.append(_day_css(d, emotions, d.isoformat() == selected, d == today, len(latest) if latest else 0))
    st.markdown("<style>" + "\n".join(css) + "</style>", unsafe_allow_html=True)

    with st.container(key="cal_card"):
        c_prev, c_title, c_next, c_today = st.columns([1, 4, 1, 2], vertical_alignment="center")
        c_prev.button("◀", key="nav_prev", on_click=_go_month, args=(-1,), width="stretch")
        c_title.markdown(f"<div class='cal-title'>{year}년 {month}월</div>", unsafe_allow_html=True)
        c_next.button("▶", key="nav_next", on_click=_go_month, args=(1,), width="stretch")
        c_today.button("오늘", key="nav_today", on_click=_go_today, width="stretch")

        with st.container(key="cal_head"):           # 요일 줄 (아래 날짜와 간격을 두기 위해 따로 묶음)
            head = st.columns(7, gap="small")
            for i, name in enumerate(WEEKDAYS):
                cls = "sun" if i == 0 else "sat" if i == 6 else ""
                head[i].markdown(f"<div class='cal-dow {cls}'>{name}</div>", unsafe_allow_html=True)

        for week in weeks:
            cols = st.columns(7, gap="small")
            for i, dn in enumerate(week):
                if not dn:
                    continue
                d = date(year, month, dn)
                items = by_day.get(d.isoformat(), [])
                cols[i].button(str(dn), key=f"day_{d.isoformat()}", on_click=_select, args=(d.isoformat(),),
                               width="stretch")

        legend = "".join(f"<span style='background:{c}'>{n}</span>" for n, c in EMOTION_COLOR.items())
        st.markdown(f"<div class='cal-legend'>{legend}</div>", unsafe_allow_html=True)

    # 선택한 날짜의 일기 (달력 아래)
    sel = date.fromisoformat(selected)
    st.markdown(f"<div class='cal-selected'>{sel.year}년 {sel.month}월 {sel.day}일 {WEEKDAYS_FULL[sel.weekday()]}</div>",
                unsafe_allow_html=True)
    day_entries = by_day.get(selected, [])
    if not day_entries:
        st.markdown("<div class='cal-empty'>이 날은 쓴 일기가 없어요</div>", unsafe_allow_html=True)
    for e in day_entries:
        if len(day_entries) > 1:
            st.caption(f"{e['summary']}")
        render_entry(e)
        st.divider()

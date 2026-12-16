"""Pillow 로 4컷 웹툰 카드 합성 + 스티커 배경 제거. (한글 글자는 이미지 모델이 못 그려서 여기서 얹는다)"""
from datetime import date as _date

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

import config

PANEL = 512
MARGIN = 24
HEADER = 240        # 큰 제목과 큰 스티커가 들어갈 높이
BG = (250, 247, 240)
INK = (40, 40, 40)


def load_font(size):
    for path in config.FONT_CANDIDATES:
        if path:
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()    # 한글이 깨질 수 있음 → README 의 폰트 안내 참고


def wrap(text, font, max_width):
    """띄어쓰기(단어) 단위로 줄바꿈한다. 한 단어가 한 줄보다 길 때만 글자 단위로 끊는다."""
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}" if cur else word
        if font.getlength(trial) <= max_width:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = ""
        if font.getlength(word) <= max_width:
            cur = word
            continue
        for ch in word:                    # 너무 긴 단어는 어쩔 수 없이 글자 단위
            if font.getlength(cur + ch) > max_width and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
    if cur:
        lines.append(cur)
    return lines


def remove_white_bg(img, tol=40, outline=10):
    """네 모서리에서 흰 배경만 지워 투명하게 만들고, 흰 테두리를 둘러 스티커처럼 만든다."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    marker = (255, 0, 255)
    for pt in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
        if rgb.getpixel(pt) != marker:
            ImageDraw.floodfill(rgb, pt, marker, thresh=tol)
    r, g, b = rgb.split()
    is_bg = ImageChops.multiply(ImageChops.multiply(r.point(lambda v: 255 if v == 255 else 0),
                                                    g.point(lambda v: 255 if v == 0 else 0)),
                                b.point(lambda v: 255 if v == 255 else 0))
    alpha = ImageChops.invert(is_bg)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sticker = img.convert("RGBA")
    sticker.putalpha(alpha)
    border = alpha.filter(ImageFilter.MaxFilter(outline * 2 + 1)).filter(ImageFilter.GaussianBlur(1))
    out.paste((255, 255, 255, 255), mask=border)
    out.alpha_composite(sticker)
    return out.crop(out.getbbox()) if out.getbbox() else out


def _narration(draw, panel_xy, text, font):
    """컷 위쪽의 설명글 상자 (대사가 없어도 상황을 알 수 있게)."""
    x, y = panel_xy
    lines = wrap(text, font, PANEL - 60)
    line_h = font.size + 5
    box_h = line_h * len(lines) + 16
    draw.rectangle([x + 12, y + 12, x + PANEL - 12, y + 12 + box_h], fill=(255, 247, 196), outline=INK, width=2)
    for i, line in enumerate(lines):
        draw.text((x + 22, y + 20 + i * line_h), line, font=font, fill=INK)


def _bubble(draw, panel_xy, text, font):
    x, y = panel_xy
    lines = wrap(text, font, PANEL - 70)
    line_h = font.size + 5
    box_h = line_h * len(lines) + 16
    x0, y0 = x + 16, y + PANEL - box_h - 16
    draw.rounded_rectangle([x0, y0, x + PANEL - 16, y + PANEL - 16], radius=16, fill="white", outline=INK, width=3)
    for i, line in enumerate(lines):
        draw.text((x0 + 14, y0 + 8 + i * line_h), line, font=font, fill=INK)   # 가는 글씨를 조금 굵게


def compose_webtoon(panels, captions, summary, day, sticker=None, narrations=None):
    """panels: PIL 4장, captions: 4줄. 2x2 컷 + 위쪽에 날짜·한 줄 요약 + 오른쪽 위 스티커."""
    width = PANEL * 2 + MARGIN * 3
    height = HEADER + PANEL * 2 + MARGIN * 3
    canvas = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(canvas)

    draw.text((MARGIN, 20), str(day), font=load_font(18), fill=(120, 120, 120))
    sticker_w = min(HEADER - 24, sticker.width) if sticker is not None else 0
    avail = width - MARGIN * 2 - (sticker_w + 20 if sticker is not None else 0)
    for size in (68, 60, 52, 46, 40):          # 제목(이전 27px 의 2.5배=68px): 두 줄 안에 들어가는 가장 큰 글씨
        title_font = load_font(size)
        lines = wrap(summary, title_font, avail)
        if len(lines) <= 2:
            break
    for i, line in enumerate(lines[:2]):
        draw.text((MARGIN, 52 + i * (size + 14)), line, font=title_font, fill=INK)

    text_font = load_font(21)      # 이전(30)보다 30% 작게
    for i, (img, cap) in enumerate(zip(panels, captions)):
        x = MARGIN + (i % 2) * (PANEL + MARGIN)
        y = HEADER + MARGIN + (i // 2) * (PANEL + MARGIN)
        canvas.paste(ImageOps.fit(img.convert("RGB"), (PANEL, PANEL)), (x, y))   # 비율이 달라도 찌그러지지 않게 중앙을 잘라 맞춤
        draw.rectangle([x, y, x + PANEL, y + PANEL], outline=INK, width=4)
        if narrations and narrations[i].strip():     # 모든 컷: 일기에서 가져온 상황 설명글 (위쪽 상자)
            _narration(draw, (x, y), narrations[i], text_font)
        if cap.strip():                              # 일기에 대사가 있는 컷: 말풍선 (아래쪽)
            _bubble(draw, (x, y), cap, text_font)

    if sticker is not None:
        s = sticker.copy()
        s.thumbnail((HEADER - 24, HEADER - 24), Image.LANCZOS)   # 헤더 안에서 최대한 크게 (컷과 겹치지 않음). 작은 이미지는 키워서 맞춤
        if s.width < HEADER - 24 and s.height < HEADER - 24:
            scale = (HEADER - 24) / max(s.size)
            s = s.resize((int(s.width * scale), int(s.height * scale)), Image.LANCZOS)
        canvas.paste(s, (width - s.width - MARGIN, 12), s)
    return canvas


def today():
    return _date.today().isoformat()

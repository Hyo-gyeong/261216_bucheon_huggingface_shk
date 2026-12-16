"""일기 보존: 원문·요약·기분은 SQLite, 이미지는 파일로 저장한다. (data/ 는 git 에 올리지 않음)"""
import json
import sqlite3
from pathlib import Path

from PIL import Image

import config


def _conn():
    config.IMG_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS diary (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        day TEXT NOT NULL,
        text TEXT NOT NULL,
        summary TEXT,
        emotion TEXT,
        scenario TEXT,
        webtoon_path TEXT,
        sticker_path TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(diary)")]
    if "photos" not in cols:      # 예전 DB 에는 첨부 사진 칸을 추가
        conn.execute("ALTER TABLE diary ADD COLUMN photos TEXT")
    return conn


def save_entry(day, text, scenario, webtoon, sticker, photos=()):
    """일기와 이미지를 저장하고 id 를 돌려준다. 같은 날 여러 번 써도 각각 따로 보존.
    photos: [(PIL 이미지, 설명)] 사용자가 첨부한 음식·장소 사진 (지난 일기에서 다시 보고 받을 수 있게 저장)."""
    with _conn() as conn:
        cur = conn.execute("INSERT INTO diary (day, text, summary, emotion, scenario) VALUES (?,?,?,?,?)",
                           (day, text, scenario["summary"], scenario["emotion"],
                            json.dumps(scenario, ensure_ascii=False)))
        entry_id = cur.lastrowid
        web_path = config.IMG_DIR / f"{day}_{entry_id}_webtoon.png"
        webtoon.save(web_path)
        sticker_path = None
        if sticker is not None:
            sticker_path = config.IMG_DIR / f"{day}_{entry_id}_sticker.png"
            sticker.save(sticker_path)
        saved = []
        for n, (img, label) in enumerate(photos, 1):
            path = config.IMG_DIR / f"{day}_{entry_id}_photo{n}.jpg"
            img.convert("RGB").save(path, quality=92)
            saved.append({"path": str(path), "label": label})
        conn.execute("UPDATE diary SET webtoon_path=?, sticker_path=?, photos=? WHERE id=?",
                     (str(web_path), str(sticker_path) if sticker_path else None,
                      json.dumps(saved, ensure_ascii=False), entry_id))
    return entry_id


def parse_photos(raw):
    """DB 의 photos 칸(JSON 문자열)을 [{'path','label'}] 로. 비어 있거나 깨졌으면 []."""
    try:
        return json.loads(raw) if raw else []
    except ValueError:
        return []


def list_entries():
    with _conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM diary ORDER BY day DESC, id DESC")]


def delete_entry(entry_id):
    with _conn() as conn:
        row = conn.execute("SELECT webtoon_path, sticker_path, photos FROM diary WHERE id=?", (entry_id,)).fetchone()
        conn.execute("DELETE FROM diary WHERE id=?", (entry_id,))
    if row:
        extra = [x["path"] for x in parse_photos(row["photos"])]
        for p in (row["webtoon_path"], row["sticker_path"], *extra):
            if p:
                try:
                    Path(p).unlink(missing_ok=True)
                except OSError:
                    pass


# ---------------------------------------------------------------- 내 프로필 (사진·캐릭터·스타일을 기억해 둠)
def save_profile(photo, character, style):
    """처음 올린 사진과 만든 캐릭터, 고른 느낌을 저장한다. 다시 저장하면 덮어쓰기(= 수정)."""
    config.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    photo.convert("RGB").save(config.PHOTO_PATH)
    character.convert("RGB").save(config.CHARACTER_PATH)
    config.PROFILE_JSON.write_text(json.dumps({"style": style}, ensure_ascii=False), encoding="utf-8")


def load_profile():
    """저장된 프로필을 {'photo','character','style'} 로. 없거나 깨졌으면 None."""
    try:
        style = json.loads(config.PROFILE_JSON.read_text(encoding="utf-8"))["style"]
        with Image.open(config.PHOTO_PATH) as p, Image.open(config.CHARACTER_PATH) as c:
            return {"photo": p.convert("RGB"), "character": c.convert("RGB"),
                    "style": {**config.DEFAULT_STYLE, **style}}
    except (OSError, KeyError, ValueError):
        return None


def delete_profile():
    for p in (config.PHOTO_PATH, config.CHARACTER_PATH, config.PROFILE_JSON):
        p.unlink(missing_ok=True)

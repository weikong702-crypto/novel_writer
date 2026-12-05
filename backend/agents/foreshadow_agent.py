import json
import time

from services.ai_service import call_ollama
from services.skill_service import get_section, record_feedback
from models import Chapter, Foreshadowing
from config import db

FORESHADOW_SCHEMA = {
    "type": "object",
    "required": ["foreshadowings"],
    "properties": {
        "foreshadowings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["description", "importance"],
                "properties": {
                    "description": {"type": "string", "description": "伏笔内容，一句话描述"},
                    "importance": {"type": "string", "description": "critical/normal/minor"}
                }
            }
        }
    }
}

EXTRACT_PROMPT = """
你是一位小说编辑。请阅读下面这一章正文，找出其中埋下的所有伏笔、悬念、未解之谜。

【章节正文】
{content}

【要求】
1. 只提取真正需要后续解释的伏笔，不要把普通情节当伏笔。
2. importance 判定标准：
   - critical：直接影响主线走向或主角命运，必须回收
   - normal：涉及支线、人物身世、物品来历
   - minor：氛围性悬念，可有可无
3. 如果本章没有伏笔，返回空数组。
4. 只输出 JSON。
"""


def extract_foreshadowings(chapter_id: int, model: str, use_remote: bool = False) -> list:
    chapter = Chapter.query.get(chapter_id)
    if not chapter or not chapter.content:
        return []

    prompt = get_section('foreshadow.extract').format(content=chapter.content[:6000])

    started_at = time.time()
    # lenient=True：远程模型偶尔返回的伏笔条目缺 description，
    # 严格校验会把整批当失败抛错；宽松模式下交由此处自行捞取可用描述，
    # 捞不到就当成"本章无伏笔"，绝不影响正文已保存的结果。
    result = call_ollama(
        prompt=prompt,
        schema=FORESHADOW_SCHEMA,
        model=model,
        temperature=0,
        use_remote=use_remote,
        lenient=True,
    )

    saved = []
    items = result.get("foreshadowings", []) if isinstance(result, dict) else (
        result if isinstance(result, list) else [])
    for item in items:
        if not isinstance(item, dict):
            continue
        description = (item.get("description") or item.get("content") or "").strip()
        if not description:
            continue
        importance = item.get("importance", "normal")
        if importance not in ('critical', 'normal', 'minor'):
            importance = 'normal'
        existing = Foreshadowing.query.filter_by(
            novel_id=chapter.volume.novel_id,
            chapter_id=chapter.id,
            description=description,
        ).first()
        if existing:
            saved.append(existing)
            continue
        fs = Foreshadowing(
            novel_id=chapter.volume.novel_id,
            chapter_id=chapter.id,
            buried_chapter_number=chapter.chapter_number,
            description=description,
            importance=importance,
            status="pending"
        )
        db.session.add(fs)
        saved.append(fs)
    db.session.commit()
    record_feedback(
        'generate',
        novel_id=chapter.volume.novel_id,
        chapter_id=chapter.id,
        section_key='foreshadow.extract',
        input_text=(chapter.content or '')[:2000],
        output_text=json.dumps(result, ensure_ascii=False),
        word_count=len(chapter.content or ''),
        duration_ms=int((time.time() - started_at) * 1000),
    )
    return saved
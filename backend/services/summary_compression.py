import json
import time

from loguru import logger
from config import db
from models.novel import Volume, Chapter, VolumeSummary, MajorEvent
from services.ai_service import call_ollama, AIServiceError
from services.skill_service import get_section, record_feedback
from datetime import datetime


VOLUME_SUMMARY_SCHEMA = {
    "type": "object",
    "required": ["summary", "key_events", "character_arcs"],
    "properties": {
        "summary": {"type": "string", "description": "本卷整体情节摘要，400-600字"},
        "key_events": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["chapter", "event", "significance"],
                "properties": {
                    "chapter": {"type": "integer"},
                    "event": {"type": "string"},
                    "significance": {"type": "integer", "description": "1-10"}
                }
            }
        },
        "character_arcs": {
            "type": "object",
            "description": "key为角色名，value为该角色在本卷的成长变化描述"
        }
    }
}

VOLUME_SUMMARY_PROMPT = """
你是一位小说编辑。请根据本卷所有章节的摘要，生成一份压缩的卷级记忆。

【卷信息】
卷名：{volume_title}
卷号：第{volume_number}卷

【各章节摘要】
{chapter_summaries}

【要求】
1. 生成一份400-600字的卷整体摘要，涵盖主线推进、关键转折、角色成长。
2. 列出本卷最重要的3-8个关键事件（含章节号）。
3. 总结每个主要角色在本卷的成长弧（变化）。
4. 只输出 JSON。
"""

EVENT_EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "event_type": {"type": "string"},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "involved_characters": {"type": ["array", "string"]},
                    "significance": {"type": ["integer", "number"]},
                    "significance_level": {"type": "string"},
                    "event": {"type": "string"},
                    "chapter": {"type": ["integer", "string"]},
                    "type": {"type": "string"}
                }
            }
        }
    }
}

EVENT_EXTRACT_PROMPT = """
你是一位小说事件分析师。请阅读本章正文，提取其中发生的重大事件（对主线有长期影响的事件）。

【章节标题】{title}
【正文】
{content}

【事件类型说明】
- battle: 重要战斗/战争
- breakthrough: 角色突破/晋级
- death: 重要角色死亡
- alliance: 结盟/联合
- betrayal: 背叛/决裂
- discovery: 发现秘密/宝物/地点
- other: 其他重要事件

【要求】
1. 只提取真正重要的、会对后续剧情产生长期影响的事件。
2. 普通日常互动、过渡性情节不要提取。
3. significance 1-10，10为最高。
4. 只输出 JSON。
"""


def generate_volume_summary(volume_id: int, model: str, use_remote: bool = False):
    """为一卷生成群组摘要"""
    volume = Volume.query.get(volume_id)
    if not volume:
        raise ValueError("卷不存在")

    chapters = Chapter.query.filter_by(volume_id=volume_id)\
        .order_by(Chapter.chapter_number).all()
    if not chapters:
        raise ValueError("该卷没有章节")

    # 收集所有章节的摘要
    summaries_text = []
    for ch in chapters:
        if ch.detailed_summary:
            summaries_text.append(f"第{ch.chapter_number}章 {ch.title or ''}：{ch.detailed_summary}")

    if not summaries_text:
        raise ValueError("该卷没有任何章节摘要，请先生成摘要")

    all_summaries = "\n\n".join(summaries_text)

    prompt = get_section('compression.volume_summary').format(
        volume_title=volume.title or f"第{volume.volume_number}卷",
        volume_number=volume.volume_number,
        chapter_summaries=all_summaries
    )

    try:
        started_at = time.time()
        result = call_ollama(
            prompt=prompt,
            schema=VOLUME_SUMMARY_SCHEMA,
            model=model,
            temperature=0,
            use_remote=use_remote
        )
    except AIServiceError as e:
        logger.error(f"卷摘要生成失败: {e}")
        raise
    duration_ms = int((time.time() - started_at) * 1000)

    # 保存或更新
    vs = VolumeSummary.query.filter_by(volume_id=volume_id).first()
    if not vs:
        vs = VolumeSummary(volume_id=volume_id)
        db.session.add(vs)

    vs.summary = result.get("summary", "")
    vs.key_events = json.dumps(result.get("key_events", []), ensure_ascii=False)
    vs.character_arcs = json.dumps(result.get("character_arcs", {}), ensure_ascii=False)
    vs.generated_at = datetime.now()
    db.session.commit()
    record_feedback(
        'generate',
        novel_id=volume.novel_id,
        section_key='compression.volume_summary',
        input_text=all_summaries[:2000],
        output_text=json.dumps(result, ensure_ascii=False),
        word_count=len(all_summaries),
        duration_ms=duration_ms,
    )
    logger.info(f"卷{volume.volume_number}群组摘要生成完成")


def refresh_volume_summary_if_complete(volume_id: int, model: str, use_remote: bool = False) -> bool:
    """本卷章节齐备且都已有摘要时，重算卷级摘要；否则直接跳过。

    正文每次更新后都会调用，但只有「整卷写完」才真正触发一次模型调用，
    避免按章顺序生成时每章都额外跑一次卷摘要。返回是否执行了重算。
    """
    volume = Volume.query.get(volume_id)
    if not volume:
        return False
    chapters = Chapter.query.filter_by(volume_id=volume_id)\
        .order_by(Chapter.chapter_number).all()
    if not chapters:
        return False
    planned = volume.planned_chapters or 0
    # 卷里还缺章（规划了但尚未生成）时不算写完
    if planned and len(chapters) < planned:
        return False
    # 必须所有章节都有正文与摘要，卷摘要才是完整可靠的
    if not all((ch.content or '').strip() and (ch.detailed_summary or '').strip()
               for ch in chapters):
        return False
    generate_volume_summary(volume_id, model, use_remote=use_remote)
    return True


def extract_major_events(chapter_id: int, model: str, use_remote: bool = False):
    """从单章中提取重大事件"""
    chapter = Chapter.query.get(chapter_id)
    if not chapter or not chapter.content:
        raise ValueError("章节不存在或尚无正文")

    prompt = get_section('compression.event_extract').format(
        title=chapter.title or '',
        content=chapter.content[:8000]
    )

    try:
        started_at = time.time()
        result = call_ollama(
            prompt=prompt,
            schema=EVENT_EXTRACT_SCHEMA,
            model=model,
            temperature=0,
            use_remote=use_remote
        )
    except AIServiceError as e:
        logger.error(f"事件提取失败: {e}")
        raise
    duration_ms = int((time.time() - started_at) * 1000)

    if not isinstance(result, dict):
        return
    if "events" in result:
        events = result.get("events", [])
    elif "title" in result or "event" in result:
        events = [result]
    else:
        events = []
    if not events:
        return

    from models import Character
    characters = Character.query.filter_by(novel_id=chapter.volume.novel_id).all()
    name_to_id = {c.name: c.id for c in characters}

    for raw_evt in events:
        if not isinstance(raw_evt, dict):
            continue

        title = str(raw_evt.get("title") or raw_evt.get("event") or raw_evt.get("description", "") or "未命名事件")
        event_type = str(raw_evt.get("event_type") or raw_evt.get("type") or "other")[:50]
        description = str(raw_evt.get("description") or raw_evt.get("event") or title)
        significance = raw_evt.get("significance") or raw_evt.get("significance_level", 5)
        try:
            significance = int(significance)
        except (ValueError, TypeError):
            significance = 5
        significance = max(1, min(10, significance))

        existing = MajorEvent.query.filter_by(
            novel_id=chapter.volume.novel_id, title=title[:200]
        ).first()
        if existing:
            continue

        involved_raw = raw_evt.get("involved_characters", [])
        involved_ids = []
        if isinstance(involved_raw, list):
            for cn in involved_raw:
                cid = name_to_id.get(str(cn))
                if cid:
                    involved_ids.append(cid)
        elif isinstance(involved_raw, str) and involved_raw:
            for cn in involved_raw.split(","):
                cid = name_to_id.get(cn.strip())
                if cid:
                    involved_ids.append(cid)

        major_event = MajorEvent(
            novel_id=chapter.volume.novel_id,
            chapter_id=chapter.id,
            chapter_number=chapter.chapter_number,
            event_type=event_type,
            title=title[:200],
            description=description,
            involved_characters=json.dumps(involved_ids, ensure_ascii=False),
            significance=significance
        )
        db.session.add(major_event)

    db.session.commit()
    record_feedback(
        'generate',
        novel_id=chapter.volume.novel_id,
        chapter_id=chapter.id,
        section_key='compression.event_extract',
        input_text=(chapter.content or '')[:2000],
        output_text=json.dumps(result, ensure_ascii=False),
        word_count=len(chapter.content or ''),
        duration_ms=duration_ms,
    )
    logger.info(f"章节{chapter.chapter_number}提取了事件")
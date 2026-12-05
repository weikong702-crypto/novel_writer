import json
import re
import time

from loguru import logger

from services.ai_service import call_ollama
from services.skill_service import get_section, record_feedback
from services.story_context import build_story_context
from agents.schemas import CHAPTER_OUTLINE_SCHEMA, CHAPTER_BATCH_OUTLINE_SCHEMA
from models import Chapter, Volume, Novel
from config import db

# 章节大纲提示词模板
GENERATE_CHAPTER_OUTLINE_PROMPT = """
你是一位专业的长篇小说章节细纲设计师。请依据已确认卷纲和整卷进度生成本章细纲。

【本卷信息】
小说标题：{title}
卷号：{volume_number}
卷名：{volume_title}
完整卷纲：{volume_core_conflict}
卷关键事件：{volume_key_events}

【本卷已有章节】
{existing_chapters}

【本章节信息】
章节号：{chapter_number}
本卷计划总章节数：{total_chapters_in_volume}

【内容要求】
1. core_event：只规划本章能完成的一个场景目标或冲突推进，50-150字；不得写完后续章节或解决本卷大事件。
2. characters_involved：出场角色列表，至少1个，不超过5个，优先使用人工设定人物。
3. key_dialogue_or_action：本章关键对话或动作，30-80字。
4. emotional_tone：与本章在整卷中的阶段匹配。
5. cliffhanger：由本章具体未解决动作、发现或危险形成，不得使用“真正的挑战才刚刚开始”等空泛总结。
6. estimated_words：通常在2500-4000字之间。
7. 非最后一章不得解决卷核心大事件；最后一章也只收束本卷，并保留下一卷钩子。

只输出符合 JSON Schema 的对象。
"""

BATCH_CHAPTER_OUTLINE_PROMPT = """你是一位长篇小说章节规划编辑。请把下面已确认的卷纲拆成完整的 {total_chapters} 章路线。

【本卷】
第 {volume_number} 卷《{volume_title}》
{volume_outline}

【已有章节（已有正文不得推翻）】
{existing_chapters}

【拆分要求】
1. 返回第1章至第{total_chapters}章的完整连续路线，每章只承担一个明确的场景目标、阻碍或信息增量。
2. 所有章节共同推进同一个卷级大事件，小事件为大事件服务；不得把每章写成独立故事。
3. 前段建立处境与规则，中段遭遇升级、尝试与代价，后段才逼近解决；只有最后一章可以解决本卷大事件。
4. 如果本卷需要15章，第1章就不能写完整个事件，也不得用总结句假装后续还有挑战。
5. 人物必须使用统一上下文中的姓名和设定；每章 cliffhanger 必须是具体动作、发现、异常或未完成对话。
6. 已有章节作为固定事实保持衔接，新增章节填补空白，不重复已有事件。

只输出包含 chapters 数组的 JSON 对象。
"""

OUTPUT_CONSTRAINT = """

    【输出格式强制要求】
    1. 只输出一个合法的JSON对象，不允许任何解释性文字。
    2. 不允许使用Markdown代码块包裹。
    3. 所有字符串使用双引号。
    4. 不允许注释、尾随逗号。
    5. 字段缺失时填空字符串""或空数组[]。
    6. 数字字段必须是纯数字。
    7. 输出以 { 开头，以 } 结尾。
"""


def _volume_data(volume):
    try:
        data = json.loads(volume.outline_data or '{}')
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def chapter_outline_text(result):
    """保存完整可读章纲，正文生成不再只看到一句核心事件。"""
    lines = [f"本章核心事件：{result.get('core_event', '')}"]
    characters = result.get('characters_involved') or []
    if isinstance(characters, list) and characters:
        lines.append('出场角色：' + '、'.join(str(c) for c in characters))
    if result.get('key_dialogue_or_action'):
        lines.append(f"关键对话/动作：{result['key_dialogue_or_action']}")
    if result.get('emotional_tone'):
        lines.append(f"情绪基调：{result['emotional_tone']}")
    if result.get('cliffhanger'):
        lines.append(f"本章结束时的具体悬念：{result['cliffhanger']}")
    return '\n'.join(lines)


def _existing_info(volume_id):
    chapters = Chapter.query.filter_by(volume_id=volume_id).order_by(Chapter.chapter_number).all()
    return chapters, [
        {
            'chapter_number': ch.chapter_number,
            'title': ch.title or '',
            'outline': ch.outline or '',
            'core_event': _extract_core_event(ch.outline),
            'has_content': bool(ch.content),
        }
        for ch in chapters
    ]


def _apply_outline(chapter, result):
    chapter.title = result.get('title') or chapter.title or f"第{chapter.chapter_number}章"
    chapter.outline = chapter_outline_text(result)
    chapter.status = 'completed' if chapter.content else 'outline'


def _norm_text(text):
    return re.sub(r'[^\w\u4e00-\u9fff]', '', text or '').lower()


def _extract_core_event(outline_text):
    """从已保存的可读章纲里提取『本章核心事件』行，用于重复比对。

    旧数据/批量规划的 outline 可能是整段文本，这里尽量抽出核心事件那一行；
    抽不到时返回空串，由调用方退化为整段比对。
    """
    if not outline_text:
        return ''
    m = re.search(r'本章核心事件[：:]\s*(.+)', outline_text)
    return (m.group(1) or '').strip() if m else ''


def _title_key(text):
    """标题比较键：去掉标点和"的/了"这类虚词，"影子的裂痕"与"影子裂痕"视为同一标题。"""
    return _norm_text(text).replace('的', '').replace('了', '')


def _shingle_set(text, size=12):
    """字符级 n-gram 集合，用于抓核心事件被换皮重写的情况。"""
    t = _norm_text(text)
    if len(t) < size:
        return set()
    return {t[i:i + size] for i in range(len(t) - size + 1)}


def _too_similar(text_a, text_b, title_mode=False):
    """标题/核心事件的重复判定：归一化相等、长前缀相同、12字切片重合或二元组重合度过高。"""
    if title_mode:
        key_a, key_b = _title_key(text_a), _title_key(text_b)
        if key_a and key_a == key_b:
            return True
    a, b = _norm_text(text_a), _norm_text(text_b)
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) >= 12 and len(b) >= 12 and a[:12] == b[:12]:
        return True
    # 12 字切片重合率 >= 40%：核心事件常被同义换皮重写，二元组（2字）太松抓不到
    sa, sb = _shingle_set(a), _shingle_set(b)
    if sa and sb:
        if len(sa & sb) / len(sa | sb) >= 0.4:
            return True
    grams_a = {a[i:i + 2] for i in range(len(a) - 1)}
    grams_b = {b[i:i + 2] for i in range(len(b) - 1)}
    if not grams_a or not grams_b:
        return False
    return len(grams_a & grams_b) / len(grams_a | grams_b) >= 0.5


def _find_outline_conflict(result, existing_info, exclude_number=None):
    """检查生成的章纲是否与已有章节重复，返回冲突描述（无冲突返回空串）。"""
    title = result.get('title') or ''
    event = result.get('core_event') or ''
    for info in existing_info:
        if exclude_number and info.get('chapter_number') == exclude_number:
            continue
        old_title = info.get('title') or ''
        # 核心事件与核心事件比：旧 outline 存的是整段可读文本，先抽出核心事件那一行；
        # 抽不到才退化为整段比对，避免短句 core_event 被长文本稀释而漏判。
        old_event = info.get('core_event') or _extract_core_event(info.get('outline') or '')
        old_outline = info.get('outline') or ''
        if title and old_title and _too_similar(title, old_title, title_mode=True):
            return f"标题与第{info['chapter_number']}章《{old_title}》重复"
        compare_target = old_event if old_event else old_outline
        if event and compare_target and _too_similar(event, compare_target):
            return f"核心事件与第{info['chapter_number']}章重复"
    return ''


def _chapter_anchor_hint(volume_data, chapter_number, total_chapters):
    """把卷纲关键事件按章节位置分配到各章，避免模型每章都写同一个桥段。"""
    key_events = volume_data.get('key_events') or []
    if not isinstance(key_events, list) or not key_events:
        return ''
    total = max(int(total_chapters or 1), 1)
    index = min(len(key_events) - 1, int((max(chapter_number, 1) - 1) * len(key_events) / total))
    span_start = int(index * total / len(key_events)) + 1
    step = chapter_number - span_start + 1
    return (
        f"\n\n【本章任务锚点（必须遵守）】\n"
        f"本卷第 {chapter_number} 章，对应卷纲关键事件第 {index + 1} 条：{key_events[index]}\n"
        f"该关键事件拆到第 {span_start} 章起推进，本章是本事件下的第 {max(step, 1)} 个推进步骤，"
        f"只能写这一步的新场景与新信息，不得重复其他关键事件或其他章节已经完成的情节。"
    )


def _build_forbidden_block(existing_info, extra_titles, chapter_number):
    lines = ['\n\n【已写过，绝对禁止重复】']
    for info in existing_info:
        if info.get('chapter_number') == chapter_number:
            continue
        core_event = (info.get('core_event') or _extract_core_event(info.get('outline') or '')
                      or (info.get('outline') or '').split('\n')[0].replace('本章核心事件：', ''))
        lines.append(f"- 第{info['chapter_number']}章《{info.get('title') or ''}》：{core_event[:60]}")
    for title in extra_titles:
        if title:
            lines.append(f"- 本次已被否决的重复标题：《{title}》")
    lines.append(
        "上面的场景、事件、推进方式、标题全部不得再用。"
        "必须换新的地点、新的人物动作、新的信息增量，写出与前文明显不同的情节。"
    )
    return '\n'.join(lines)


def generate_chapter_outline(volume_id: int, chapter_number: int, model: str, use_remote: bool = False) -> dict:
    volume = Volume.query.get(volume_id)
    if not volume:
        raise ValueError('卷不存在')
    if volume.status not in ('confirmed', 'chapters_ready'):
        raise ValueError('请先在卷管理中确认卷纲，再生成章纲')
    novel = Novel.query.get(volume.novel_id)
    if not novel:
        raise ValueError('小说不存在')

    chapters, existing_info = _existing_info(volume_id)
    total_chapters = max(volume.planned_chapters or 0, len(chapters), chapter_number)
    if not total_chapters:
        total_chapters = max(1, chapter_number)
    volume_data = _volume_data(volume)
    prompt = get_section('chapter.outline').format(
        title=novel.title or '',
        volume_number=volume.volume_number,
        volume_title=volume.title or '',
        volume_core_conflict=volume.summary or '',
        volume_key_events=json.dumps(volume_data.get('key_events', []), ensure_ascii=False),
        existing_chapters=json.dumps(existing_info, ensure_ascii=False) if existing_info else '暂无',
        chapter_number=chapter_number,
        total_chapters_in_volume=total_chapters,
    )
    prompt += '\n\n【统一故事上下文】\n' + build_story_context(novel)
    prompt += _chapter_anchor_hint(volume_data, chapter_number, total_chapters)
    prompt += get_section('chapter.output_constraint')

    started_at = time.time()
    result = call_ollama(
        prompt=prompt, schema=CHAPTER_OUTLINE_SCHEMA, model=model,
        temperature=0, use_remote=use_remote,
    )

    # 小模型会反复写同一个桥段（同标题、同核心事件），必须校验后带禁止清单重写。
    conflict = _find_outline_conflict(result, existing_info, exclude_number=chapter_number)
    rejected_titles = [result.get('title') or '']
    for attempt in range(2):
        if not conflict:
            break
        logger.warning(f'第{chapter_number}章章纲重复（{conflict}），第 {attempt + 1} 次重写')
        retry_prompt = prompt + _build_forbidden_block(existing_info, rejected_titles, chapter_number)
        result = call_ollama(
            prompt=retry_prompt, schema=CHAPTER_OUTLINE_SCHEMA, model=model,
            temperature=0, use_remote=use_remote,
        )
        rejected_titles.append(result.get('title') or '')
        conflict = _find_outline_conflict(result, existing_info, exclude_number=chapter_number)

    if conflict:
        raise ValueError(
            f'第{chapter_number}章章纲连续 3 次与已有章节重复（{conflict}），已拒绝保存。'
            f'请调整卷纲关键事件，或换用更强的模型重新生成。'
        )

    chapter = Chapter.query.filter_by(volume_id=volume_id, chapter_number=chapter_number).first()
    if not chapter:
        chapter = Chapter(volume_id=volume_id, chapter_number=chapter_number)
        db.session.add(chapter)
    _apply_outline(chapter, result)
    volume.status = 'chapters_ready'
    db.session.commit()
    output_text = json.dumps(result, ensure_ascii=False)
    record_feedback(
        'generate', novel_id=novel.id, chapter_id=chapter.id, section_key='chapter.outline',
        input_text=prompt, output_text=output_text, word_count=len(output_text),
        duration_ms=int((time.time() - started_at) * 1000),
    )
    return result


def generate_batch_chapter_outlines(volume_id: int, chapter_count: int, model: str,
                                    use_remote: bool = False, overwrite: bool = False) -> dict:
    """一次规划整卷路线；默认只填补空白，不覆盖人工章纲或任何已有正文。"""
    volume = Volume.query.get(volume_id)
    if not volume:
        raise ValueError('卷不存在')
    if volume.status not in ('confirmed', 'chapters_ready'):
        raise ValueError('请先确认并保存卷纲')
    novel = Novel.query.get(volume.novel_id)
    if not novel:
        raise ValueError('小说不存在')

    chapters, existing_info = _existing_info(volume_id)
    max_existing = max((ch.chapter_number for ch in chapters), default=0)
    try:
        requested = int(chapter_count or volume.planned_chapters or 12)
    except (TypeError, ValueError):
        raise ValueError('计划章数格式不正确')
    requested = max(1, min(requested, 100))
    total = max(requested, max_existing)
    prompt = get_section('chapter.batch_outline').format(
        total_chapters=total,
        volume_number=volume.volume_number,
        volume_title=volume.title or '',
        volume_outline=volume.summary or '',
        existing_chapters=json.dumps(existing_info, ensure_ascii=False) if existing_info else '暂无',
    )
    prompt += '\n\n【统一故事上下文】\n' + build_story_context(novel)
    prompt += get_section('chapter.output_constraint')

    started_at = time.time()
    result = call_ollama(
        prompt=prompt, schema=CHAPTER_BATCH_OUTLINE_SCHEMA, model=model,
        temperature=0, use_remote=use_remote, timeout=900,
        extra_options={'num_predict': 16384},
        remote_max_tokens=8000,
    )
    planned = result.get('chapters', []) if isinstance(result, dict) else []
    if not isinstance(planned, list) or not planned:
        raise ValueError('模型未返回有效章纲，请重试')

    # 整批校验：标题/核心事件重复属于凑数内容，整批拒绝保存
    seen = [{k: v for k, v in info.items()} for info in existing_info]
    for chapter_number, item in enumerate(planned[:total], 1):
        if not isinstance(item, dict):
            continue
        probe = {'title': item.get('title') or '', 'core_event': item.get('core_event') or ''}
        conflict = _find_outline_conflict(probe, seen, exclude_number=chapter_number)
        if conflict:
            raise ValueError(
                f'章纲规划出现重复内容（第{chapter_number}章{conflict}），已整批拒绝保存。'
                f'请减少章数或换用更强的模型重试。'
            )
        seen.append({'chapter_number': chapter_number, 'title': probe['title'],
                     'outline': probe['core_event'], 'core_event': probe['core_event'],
                     'has_content': False})

    chapter_map = {ch.chapter_number: ch for ch in chapters}
    touched = []
    created_count = updated_count = skipped_count = 0
    for chapter_number, item in enumerate(planned[:total], 1):
        if not isinstance(item, dict):
            skipped_count += 1
            continue
        chapter = chapter_map.get(chapter_number)
        if chapter and chapter.content:
            skipped_count += 1
            continue
        if chapter and chapter.outline and not overwrite:
            skipped_count += 1
            continue
        if not chapter:
            chapter = Chapter(volume_id=volume_id, chapter_number=chapter_number)
            db.session.add(chapter)
            chapter_map[chapter_number] = chapter
            created_count += 1
        else:
            updated_count += 1
        normalized = dict(item)
        normalized['chapter_number'] = chapter_number
        _apply_outline(chapter, normalized)
        touched.append(chapter)

    volume.planned_chapters = total
    volume.status = 'chapters_ready'
    db.session.commit()
    output_text = json.dumps(result, ensure_ascii=False)
    record_feedback(
        'generate', novel_id=novel.id, section_key='chapter.batch_outline',
        input_text=prompt, output_text=output_text, word_count=len(output_text),
        duration_ms=int((time.time() - started_at) * 1000),
    )
    return {
        'items': touched,
        'created_count': created_count,
        'updated_count': updated_count,
        'skipped_count': skipped_count,
        'returned_count': len(planned),
        'total_chapters': total,
        'is_complete_plan': len(planned) >= total,
    }

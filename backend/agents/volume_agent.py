import json
import time

from services.ai_service import call_ollama
from services.skill_service import get_section, record_feedback
from services.story_context import build_story_context
from agents.schemas import VOLUME_OUTLINE_SCHEMA, VOLUME_PLAN_SCHEMA
from services.scale_service import long_scale, plan_scale_block
from models import Volume, Novel
from config import db

# 卷大纲提示词模板
GENERATE_VOLUME_OUTLINE_PROMPT = """
你是一位经验丰富的长篇小说卷纲设计师。请根据统一故事上下文和卷号，生成该卷的详细大纲。

【本卷信息】
卷号：{volume_number}
当前规划总卷数：{total_volumes}
已有卷规划：{existing_volumes}

【内容要求】
1. core_conflict：贯穿本卷的核心大事件，100-200字。该事件只能在卷末解决，小事件必须为大事件服务。
2. main_enemy：本卷主要敌人或对抗势力，可以是人、组织、天灾、规则等。
3. key_events：至少5个按时间排列的小事件，逐步推进核心大事件，不得在第一小节就收尾。
4. start_chapter 和 end_chapter：依据大事件规模估算本卷起止位置；一个大事件可以需要十几章甚至几十章。
5. protagonist_change：主角经历整个大事件后的变化，不是开局就获得的结果。
6. cliffhanger：卷末解决本卷大事件后，引向下一卷的钩子。

【输出格式要求】
严格按照 JSON Schema 输出，只输出 JSON，不要任何额外文字。
"""

VOLUME_PLAN_PROMPT = """你是一位长篇小说总策划。请把主线总纲拆分为 {target_count} 卷的可执行规划。

【已有卷（不得覆盖）】
{existing_volumes}

【拆分原则】
1. 一卷只承担一个完整的大事件；调查、遇险、获得道具、结识同伴等小事件必须为本卷大事件服务。
2. 按因果与难度递进安排各卷，前一卷的结果必须成为后一卷的条件，不能彼此独立。
3. 使用人工设定的主角与重要人物，禁止替换主角或沿用其他故事的人物。
4. 按事件规模给出 planned_chapters：小卷可 3-8 章，常规卷约 10-20 章，庞大事件可数十章；不得一律一章收尾。
5. 每卷的 core_event 到卷末才解决；cliffhanger 必须衔接下一卷，最终卷才收束全书主线。
6. 必须返回从第1卷开始的完整 {target_count} 卷规划，已有卷仅用于保持衔接，不要跳过其规划项。

只输出符合 Schema 的 JSON 对象。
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


def _planned_chapters(result):
    value = result.get('planned_chapters')
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        try:
            value = int(result.get('end_chapter', 0)) - int(result.get('start_chapter', 1)) + 1
        except (TypeError, ValueError):
            value = 0
    return max(1, min(value or 12, 200))


def _readable_items(value):
    if not isinstance(value, list):
        return [str(value)] if value else []
    result = []
    for item in value:
        if isinstance(item, dict):
            result.append('；'.join(f'{k}：{v}' for k, v in item.items()))
        else:
            result.append(str(item))
    return [item for item in result if item]


def volume_outline_text(result):
    """同时保留完整可读卷纲与结构化数据，避免只保存核心冲突。"""
    core = result.get('core_conflict') or result.get('core_event') or ''
    lines = [f'核心大事件：{core}']
    if result.get('summary') and result.get('summary') != core:
        lines.append(f"卷纲概述：{result['summary']}")
    if result.get('main_enemy'):
        lines.append(f"主要对手/阻碍：{result['main_enemy']}")
    events = _readable_items(result.get('key_events'))
    if events:
        lines.append('关键小事件：')
        lines.extend(f'{index}. {event}' for index, event in enumerate(events, 1))
    if result.get('protagonist_change'):
        lines.append(f"主角卷末变化：{result['protagonist_change']}")
    if result.get('cliffhanger'):
        lines.append(f"卷末钩子：{result['cliffhanger']}")
    return '\n'.join(lines)


def _new_volume(novel_id, volume_number, result):
    """创建卷；该卷号已存在时复用并更新，避免重复生成时报唯一约束错误。"""
    existing = Volume.query.filter_by(novel_id=novel_id, volume_number=volume_number).first()
    if existing:
        existing.title = (result.get('title') or '').strip() or existing.title or f'第{volume_number}卷'
        existing.summary = volume_outline_text(result)
        existing.planned_chapters = _planned_chapters(result)
        existing.outline_data = json.dumps(result, ensure_ascii=False)
        # 卷纲被 AI 重写后，已确认或已生成章纲的卷需要退回待确认，避免继续沿用旧章纲
        if existing.status in ('confirmed', 'chapters_ready'):
            existing.status = 'draft'
        return existing
    volume = Volume(
        novel_id=novel_id,
        volume_number=volume_number,
        title=(result.get('title') or '').strip() or f'第{volume_number}卷',
        summary=volume_outline_text(result),
        planned_chapters=_planned_chapters(result),
        outline_data=json.dumps(result, ensure_ascii=False),
        status='draft',
    )
    db.session.add(volume)
    return volume


def generate_volume_outline(novel_id: int, volume_number: int, model: str, use_remote: bool = False) -> dict:
    novel = Novel.query.get(novel_id)
    if not novel:
        raise ValueError('小说不存在')
    existing_volumes = Volume.query.filter_by(novel_id=novel_id).order_by(Volume.volume_number).all()
    existing_info = [
        {'volume_number': v.volume_number, 'title': v.title, 'summary': v.summary}
        for v in existing_volumes
    ]
    prompt = get_section('volume.outline').format(
        volume_number=volume_number,
        total_volumes=max(volume_number, len(existing_volumes) + 1),
        existing_volumes=json.dumps(existing_info, ensure_ascii=False) if existing_info else '暂无',
    )
    prompt += '\n\n【统一故事上下文】\n' + build_story_context(novel)
    prompt += get_section('volume.output_constraint')

    started_at = time.time()
    result = call_ollama(
        prompt=prompt,
        schema=VOLUME_OUTLINE_SCHEMA,
        model=model,
        temperature=0,
        use_remote=use_remote,
    )
    _new_volume(novel_id, volume_number, result)
    db.session.commit()
    output_text = json.dumps(result, ensure_ascii=False)
    record_feedback(
        'generate', novel_id=novel_id, section_key='volume.outline',
        input_text=prompt, output_text=output_text, word_count=len(output_text),
        duration_ms=int((time.time() - started_at) * 1000),
    )
    return result


def plan_volumes(novel_id: int, target_count: int, model: str, use_remote: bool = False) -> dict:
    """按主线总纲批量生成草稿卷，不改动任何已有卷。"""
    novel = Novel.query.get(novel_id)
    if not novel:
        raise ValueError('小说不存在')
    if not (novel.outline or '').strip():
        raise ValueError('请先保存主线总纲，再规划分卷')
    # 未显式指定卷数时，按全书目标字数自动推导（百万字长篇约 20+ 卷），
    # 避免过去固定 12 卷导致体量卡在几十万字、只能手动加卷。
    if not target_count:
        target_count = long_scale(novel.target_words)['volumes']
    target_count = max(1, min(int(target_count), 40))
    existing = Volume.query.filter_by(novel_id=novel_id).order_by(Volume.volume_number).all()
    existing_info = [
        {'volume_number': v.volume_number, 'title': v.title, 'summary': v.summary}
        for v in existing
    ]
    prompt = get_section('volume.plan').format(
        target_count=target_count,
        existing_volumes=json.dumps(existing_info, ensure_ascii=False) if existing_info else '暂无',
    )
    prompt += '\n\n【统一故事上下文】\n' + build_story_context(novel)
    prompt += plan_scale_block(novel.target_words)
    prompt += get_section('volume.output_constraint')
    prompt += '''\n\n【分卷质量硬约束】
1. 禁止用重复标题、重复核心大事件或同义换皮事件凑卷数。
2. 总纲不足以支撑目标卷数时，只返回能够独立成立的较少卷数，不得重复凑数。'''

    started_at = time.time()
    result = call_ollama(
        prompt=prompt,
        schema=VOLUME_PLAN_SCHEMA,
        model=model,
        temperature=0,
        use_remote=use_remote,
        remote_max_tokens=8000,
    )
    planned = result.get('volumes', []) if isinstance(result, dict) else []
    if not isinstance(planned, list) or not planned:
        raise ValueError('模型未返回有效分卷，请重试')

    selected = planned[:target_count]
    seen = {}
    for volume_number, item in enumerate(selected, 1):
        if not isinstance(item, dict):
            raise ValueError('模型返回的分卷格式不完整，请重试；未保存新卷')
        for field, label in (('title', '标题'), ('core_event', '核心大事件')):
            value = ''.join(str(item.get(field) or '').split())
            if not value:
                continue
            key = (field, value)
            if key in seen:
                raise ValueError(
                    f'分卷结果中第{seen[key]}卷与第{volume_number}卷的{label}重复，'
                    '请减少本次卷数或补充主线总纲后重试；未保存新卷')
            seen[key] = volume_number

    existing_numbers = {v.volume_number for v in existing}
    created = []
    for volume_number, item in enumerate(planned[:target_count], 1):
        if volume_number in existing_numbers or not isinstance(item, dict):
            continue
        normalized = dict(item)
        normalized['volume_number'] = volume_number
        created.append(_new_volume(novel_id, volume_number, normalized))
    db.session.commit()
    output_text = json.dumps(result, ensure_ascii=False)
    record_feedback(
        'generate', novel_id=novel_id, section_key='volume.plan',
        input_text=prompt, output_text=output_text, word_count=len(output_text),
        duration_ms=int((time.time() - started_at) * 1000),
    )
    return {
        'items': created,
        'created_count': len(created),
        'planned_count': len(planned[:target_count]),
        'skipped_count': len(planned[:target_count]) - len(created),
    }

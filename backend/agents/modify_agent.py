import re
import time

from services.ai_service import call_ollama, AIServiceError
from services.skill_service import get_section, record_feedback
from services.story_context import build_story_context
from models import Chapter, Volume, Novel, Foreshadowing
from config import db
from utils.memory import build_context_memory
from utils.version_manager import save_version


MODIFY_SCHEMA = {
    "type": "object",
    "required": ["content", "change_summary", "affected_elements"],
    "properties": {
        "content": {"type": "string"},
        "change_summary": {"type": "string", "description": "本次修改做了什么"},
        "affected_elements": {
            "type": "array",
            "items": {"type": "string"},
            "description": "受影响的元素：角色状态/伏笔/时间线/地点等"
        }
    }
}

MODIFY_PROMPT = """
你是一位小说修稿专家。请根据用户的修改要求，改写下面这一章正文。

【上下文记忆（必须遵守，不得与之矛盾）】
{context_memory}

【原文】
{original_content}

【用户的修改要求】
{instruction}

【硬性约束】
1. 修改后的内容必须与上下文记忆中的既有设定保持一致，不得出现角色死亡复活、地名混乱、时间倒流等矛盾。
2. 如果用户要求删掉某个情节，请检查该情节是否是后续伏笔的来源，如果是，请在 change_summary 中明确指出。
3. 不要改动与修改要求无关的部分，保持原文风格。
4. 字数保持在原文的 ±20% 范围内。
5. 只输出 JSON。
"""

MODIFY_PLAIN_PROMPT = """你是一位小说修稿专家。请根据修改要求改写下面这一章正文。

【上下文记忆（必须遵守，不得与之矛盾）】
{context_memory}

【原文】
{original_content}

【用户的修改要求】
{instruction}

【硬性要求】
1. 直接输出改写后的完整正文，不要 JSON、不要解释、不要标题。
2. 必须真正落实修改要求，不能原样返回原文。
3. 不改动与修改要求无关的段落，字数保持在原文的 ±20% 范围内。
4. 与上下文记忆中的设定保持一致，不得出现人名、时间线、人物状态的矛盾。
"""


def _split_sentences(paragraph: str, max_chars: int) -> list:
    """优先按句末标点切分超长自然段，避免把一句话从中间截断。"""
    pieces = []
    current = ''
    for sentence in re.split(r'(?<=[。！？!?…；;])', paragraph):
        if not sentence:
            continue
        while len(sentence) > max_chars:
            if current:
                pieces.append(current)
                current = ''
            pieces.append(sentence[:max_chars])
            sentence = sentence[max_chars:]
        if current and len(current) + len(sentence) > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        pieces.append(current)
    return pieces or ['']


def _split_short_polish_blocks(content: str, max_chars: int = 2500) -> list:
    """按自然段与句子边界切块，保留块间分隔符，避免改写后段落结构被破坏。"""
    blocks = []
    current = ''
    current_sep = '\n\n'
    for paragraph in re.split(r'\n\s*\n', content or ''):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        for index, piece in enumerate(_split_sentences(paragraph, max_chars)):
            sep = '\n\n' if index == 0 else ''
            if current and len(current) + len(sep) + len(piece) > max_chars:
                blocks.append((current, current_sep))
                current, current_sep = piece, sep
            elif current:
                current += sep + piece
            else:
                current, current_sep = piece, sep
    if current:
        blocks.append((current, current_sep))
    return blocks


def _polish_short_chapter(chapter, novel, instruction: str, model: str, use_remote: bool) -> dict:
    """只返回候选稿；正文覆盖与版本留存由用户确认后的保存接口完成。"""
    original = chapter.content
    blocks = _split_short_polish_blocks(original)
    if not blocks:
        raise ValueError('正文为空，无法润色')
    base_instruction = (instruction or '').strip() or (
        '在不改变情节、人物状态和结局的前提下，减少重复表达，优化节奏与对话，降低 AI 腔。'
    )
    story_context = build_story_context(novel)
    polished_parts = []
    started_at = time.time()
    for index, (block, sep) in enumerate(blocks, 1):
        continuity = ''
        if polished_parts:
            continuity = (
                '\n\n【上一块润色结尾（仅用于衔接，不要重复、不要续写）】\n'
                f'{polished_parts[-1][0][-300:]}'
            )
        block_instruction = (
            f'{base_instruction}\n\n当前是整篇第 {index}/{len(blocks)} 个润色文本块。'
            '只调整该文本块，保留其中事件、对话、人物状态和结尾位置；'
            '不得补写其他文本块，不新增或删除情节，不添加标题、说明或结局。'
            f'{continuity}'
        )
        prompt = get_section('short.polish').format(
            story_context=story_context,
            original_content=block,
            instruction=block_instruction,
        )
        result = call_ollama(
            prompt=prompt, model=model, temperature=0, max_retries=2,
            timeout=900, extra_options={'num_predict': 3000},
            remote_max_tokens=3000, use_remote=use_remote, json_mode=False,
        )
        text = (result if isinstance(result, str) else str(result)).strip()
        if not text:
            raise ValueError(f'第 {index} 个文本块未返回可用润色内容，请重试')
        polished_parts.append((text, sep))

    polished = ''.join(
        (sep if i else '') + text for i, (text, sep) in enumerate(polished_parts)
    )
    record_feedback(
        'rewrite', novel_id=novel.id, chapter_id=chapter.id, section_key='short.polish',
        input_text=base_instruction, output_text=polished, word_count=len(polished),
        duration_ms=int((time.time() - started_at) * 1000),
    )
    return {
        'content': polished,
        'change_summary': '短篇整篇润色候选已生成，请确认后保存',
        'affected_elements': [],
        'requires_confirmation': True,
        'writing_mode': 'short',
        'original_content': original,
    }


def modify_chapter(chapter_id: int, instruction: str, model: str, use_remote: bool = False) -> dict:
    chapter = Chapter.query.get(chapter_id)
    if not chapter or not chapter.content:
        raise ValueError("章节不存在或尚无正文")

    volume = chapter.volume
    novel = volume.novel
    if (novel.writing_mode or 'long') == 'short':
        return _polish_short_chapter(chapter, novel, instruction, model, use_remote)

    # 长篇保持原有直接改写与后处理流程。
    save_version(chapter,operation='modify')

    context_memory = build_context_memory(
        novel_id=novel.id,
        volume_id=volume.id,
        current_chapter_number=chapter.chapter_number
    )

    prompt = get_section('modify.content').format(
        context_memory=context_memory,
        original_content=chapter.content,
        instruction=instruction
    )

    started_at = time.time()
    new_content = ''
    change_summary = ''
    affected_elements = []
    try:
        result = call_ollama(
            prompt=prompt,
            schema=MODIFY_SCHEMA,
            model=model,
            temperature=0,
            timeout=600,
            use_remote=use_remote
        )
        if isinstance(result, dict):
            new_content = (result.get('content') or '').strip()
            change_summary = result.get('change_summary') or ''
            affected_elements = result.get('affected_elements') or []
    except Exception as e:
        # 结构化输出失败很常见（小模型不擅长 JSON），退回纯文本改写而不是直接报「模型失败」
        logger.warning(f'结构化改写失败，改用纯文本改写: {e}')

    if not new_content:
        plain_prompt = MODIFY_PLAIN_PROMPT.format(
            context_memory=context_memory,
            original_content=chapter.content,
            instruction=instruction,
        )
        raw = call_ollama(
            prompt=plain_prompt,
            model=model,
            temperature=0,
            max_retries=2,
            timeout=600,
            use_remote=use_remote,
            json_mode=False,
        )
        new_content = (raw if isinstance(raw, str) else str(raw)).strip()
        change_summary = change_summary or '按修改要求重写了正文'
        if new_content.startswith('{') and '"content"' in new_content:
            # 模型仍返回了 JSON，尽力抽出 content 字段
            try:
                import json as _json
                parsed = _json.loads(new_content)
                if isinstance(parsed, dict):
                    new_content = (parsed.get('content') or '').strip()
                    change_summary = parsed.get('change_summary') or change_summary
                    affected_elements = parsed.get('affected_elements') or affected_elements
            except Exception:
                pass

    if not new_content:
        raise AIServiceError('模型没有返回修改后的正文，请检查模型服务后重试；正文未被修改')
    if len(new_content) < len(chapter.content) * 0.5:
        raise ValueError('模型返回的修改稿明显偏短，已拒绝覆盖原文；请换用其他模型或缩小修改范围后重试')

    # 保存旧版本（可选：建历史表，这里简化处理，直接覆盖）
    chapter.content = new_content
    db.session.commit()
    record_feedback(
        'rewrite',
        novel_id=novel.id,
        chapter_id=chapter.id,
        section_key='modify.content',
        input_text=instruction,
        output_text=new_content,
        word_count=len(new_content),
        duration_ms=int((time.time() - started_at) * 1000),
    )

    # 级联：重新抽取本章伏笔
    from agents.foreshadow_agent import extract_foreshadowings
    # 先清理本章原有的 pending 伏笔（已回收的不动）
    Foreshadowing.query.filter_by(
        chapter_id=chapter_id,
        status='pending'
    ).delete(synchronize_session=False)
    db.session.commit()
    extract_foreshadowings(chapter_id, model, use_remote=use_remote)

    return {
        'content': new_content,
        'change_summary': change_summary,
        'affected_elements': affected_elements,
        'requires_confirmation': False,
    }
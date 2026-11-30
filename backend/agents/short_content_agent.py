"""独立短篇的分段正文生成；不进入长篇章节记忆与伏笔后处理。"""
import time

from loguru import logger
from config import db
from models import Chapter, Novel
from services.ai_service import call_ollama, AIServiceError, iter_ollama_text
from services.skill_service import get_section, record_feedback
from services.short_service import validate_target_words
from services.story_context import build_story_context
from agents.content_agent import (
    _clean_segment, _strip_overlap, _detect_ai_style, _rewrite_ai_style,
)

SHORT_SEGMENT_NUM_PREDICT = 3000
SHORT_SEGMENT_BASE_CHARS = 3000

SHORT_SEGMENT_PROMPT = """你是一位短篇小说作者。请依据统一故事上下文和完整大纲，只写当前分段。

【统一故事上下文】
{story_context}

【当前进度】
第 {segment_number}/{segment_count} 段，本段目标约 {segment_target} 字，全文已有约 {current_len} 字。

【前文结尾】
{previous_ending}

【硬性要求】
1. 阅读大纲中的分段写作任务，只完成当前段对应的情节，不提前挪用后续段落或结局。
2. 承接前文动作、人物状态和语气，不复述前文，不另写大纲或标题。
3. 本段不是结局，不得解决核心冲突，不写总结全文、续集预告或“下一章”提示。
{anti_ai_rules}
只输出本段正文。
"""

SHORT_FINAL_SEGMENT_PROMPT = """你是一位短篇小说作者。请依据统一故事上下文和完整大纲，写出最后一段并完整收束全文。

【统一故事上下文】
{story_context}

【当前进度】
第 {segment_number}/{segment_count} 段，本段目标约 {segment_target} 字，全文已有约 {current_len} 字。

【前文结尾】
{previous_ending}

【硬性要求】
1. 承接前文并完成本段任务，落实大纲写明的结局、核心冲突结果和人物最终变化。
2. 结局必须由前文事件自然导致，不用几句话跳过高潮，不为凑字添加无意义场景。
3. 故事在此完整结束，不生成章末悬念、续集预告、“下一章”或“真正挑战才开始”式句子。
{anti_ai_rules}
只输出最后一段正文，不要标题或解释。
"""


def plan_segments(target_words):
    """返回均衡的各段目标字数，避免最后一小段只剩几个字。"""
    target = validate_target_words(target_words)
    count = (target + SHORT_SEGMENT_BASE_CHARS - 1) // SHORT_SEGMENT_BASE_CHARS
    base, extra = divmod(target, count)
    return [base + (1 if index < extra else 0) for index in range(count)]


def iter_generate_short_content(chapter_id: int, model: str, use_remote: bool = False,
                                stream: bool = True, style_rewrite: bool = True):
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        raise ValueError('短篇正文不存在')
    novel = chapter.volume.novel if chapter.volume else None
    if not novel or (novel.writing_mode or 'long') != 'short':
        raise ValueError('该章节不属于短篇作品')
    if not (novel.outline or '').strip():
        raise ValueError('请先生成并保存短篇完整大纲，再生成正文')

    target_words = validate_target_words(novel.target_words)
    segment_targets = plan_segments(target_words)
    segment_count = len(segment_targets)
    story_context = build_story_context(novel)
    anti_ai_rules = get_section('content.anti_ai_rules')
    style_reference = get_section('style.reference').strip()
    started_at = time.time()
    segments = []
    partial = {'text': ''}
    versioned = {'saved': False}
    completed = False
    model_calls = 0

    def persist_draft():
        pieces = list(segments)
        partial_text = _clean_segment(partial['text'])
        if partial_text:
            pieces.append(partial_text)
        if not pieces:
            return
        if not versioned['saved'] and chapter.content:
            from utils.version_manager import save_version
            save_version(chapter, operation='generate_content')
            versioned['saved'] = True
        chapter.content = '\n\n'.join(pieces)
        chapter.status = 'draft'
        chapter.cliffhanger = ''
        db.session.commit()

    try:
        for index, segment_target in enumerate(segment_targets, 1):
            partial['text'] = ''
            section_key = 'short.segment_final' if index == segment_count else 'short.segment'
            prompt = get_section(section_key).format(
                story_context=story_context,
                segment_number=index,
                segment_count=segment_count,
                segment_target=segment_target,
                current_len=sum(len(item) for item in segments),
                previous_ending=segments[-1][-1200:] if segments else '（这是故事开篇）',
                anti_ai_rules=anti_ai_rules,
            )
            if style_reference:
                prompt += '\n\n【文风参考（只模仿语感与句式，不得照抄情节、人名或设定）】\n' + style_reference

            yield {
                'type': 'segment_start', 'index': index,
                'total': segment_count, 'target_chars': segment_target,
            }
            model_calls += 1
            if stream and not use_remote:
                for piece in iter_ollama_text(
                        prompt, model, {'num_predict': SHORT_SEGMENT_NUM_PREDICT}, timeout=900):
                    partial['text'] += piece
                    yield {'type': 'token', 'token': piece}
            else:
                result = call_ollama(
                    prompt=prompt, model=model, temperature=0, max_retries=2,
                    timeout=900, extra_options={'num_predict': SHORT_SEGMENT_NUM_PREDICT},
                    remote_max_tokens=SHORT_SEGMENT_NUM_PREDICT,
                    use_remote=use_remote, json_mode=False,
                )
                partial['text'] = result if isinstance(result, str) else str(result)

            segment = _strip_overlap('\n\n'.join(segments), _clean_segment(partial['text']))
            if not segment:
                raise AIServiceError(f'第 {index} 段未产出正文，已保留当前草稿')
            segments.append(segment)
            partial['text'] = ''
            persist_draft()
            yield {
                'type': 'segment_end', 'index': index, 'total': segment_count,
                'chars': len(segment),
            }

        full_content = '\n\n'.join(segments)
        style_warnings = _detect_ai_style(full_content)
        rewritten_count = 0
        if style_rewrite and style_warnings:
            yield {'type': 'phase', 'phase': 'style_rewrite'}
            full_content, rewritten_count = _rewrite_ai_style(
                full_content, model, use_remote=use_remote, max_rewrite=segment_count,
                remote_max_tokens=SHORT_SEGMENT_NUM_PREDICT)
            if rewritten_count:
                style_warnings = _detect_ai_style(full_content)

        yield {'type': 'phase', 'phase': 'saving'}
        if not versioned['saved'] and chapter.content:
            from utils.version_manager import save_version
            save_version(chapter, operation='generate_content')
            versioned['saved'] = True
        chapter.content = full_content
        chapter.title = novel.title
        chapter.status = 'completed'
        chapter.cliffhanger = ''
        db.session.commit()
        completed = True

        record_feedback(
            'generate', novel_id=novel.id, chapter_id=chapter.id,
            section_key='short.segment', input_text=story_context, output_text=full_content,
            word_count=len(full_content), duration_ms=int((time.time() - started_at) * 1000),
            self_check_warnings=style_warnings,
        )
        yield {
            'type': 'done', 'done': True,
            'result': {
                'title': novel.title, 'content': full_content,
                'word_count': len(full_content), 'target_chars': target_words,
                'target_words': target_words, 'writing_mode': 'short',
                'segments': segment_count, 'total_segments': segment_count,
                'model_calls': model_calls, 'cliffhanger': '',
                'style_warnings': style_warnings,
                'style_rewrite_applied': rewritten_count > 0,
                'style_rewrite_count': rewritten_count,
                'postprocess_warnings': [], 'postprocess_summary': None,
                'next_chapter_id': None, 'next_chapter_number': None, 'next_chapter_title': '',
            },
        }
    finally:
        if not completed:
            try:
                persist_draft()
            except Exception:
                db.session.rollback()
                logger.exception('短篇草稿保存失败')


def generate_short_content(chapter_id: int, model: str, use_remote: bool = False,
                           style_rewrite: bool = True) -> dict:
    result = None
    for event in iter_generate_short_content(
            chapter_id, model, use_remote=use_remote, stream=False, style_rewrite=style_rewrite):
        if event.get('type') == 'done':
            result = event['result']
    if result is None:
        raise AIServiceError('短篇正文生成未产出结果，已保留当前草稿')
    return result

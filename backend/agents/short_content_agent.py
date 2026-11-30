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
    _strip_repeated_sentences, _cross_segment_dedupe, _full_text_dedupe,
)

SHORT_SEGMENT_NUM_PREDICT = 6000
SHORT_SEGMENT_BASE_CHARS = 5000
# 单段低于目标字数的这个比例视为没写完，需要就地补写
SHORT_SEGMENT_MIN_RATIO = 0.7
# 全文低于目标字数的这个比例，追加补写段
SHORT_TOTAL_MIN_RATIO = 0.85

SHORT_SEGMENT_PROMPT = """你是一位成熟的短篇小说作者。请依据统一故事上下文和完整大纲，只写当前分段。

【统一故事上下文】
{story_context}

【当前进度】
第 {segment_number}/{segment_count} 段，本段目标约 {segment_target} 字，全文已有约 {current_len} 字。

【前文结尾（仅用于衔接，不得复述或改写）】
{previous_ending}

【硬性要求】
1. 阅读大纲中的分段写作任务，只完成当前段对应的情节，不提前挪用后续段落。
2. 承接前文最后一个动作、对话或事件，不要复述前文已经写过的场景、对话或心理活动。
3. 本段不是结局，不得解决核心冲突，不写总结全文、续集预告。
4. 段落之间用自然的场景转换衔接，不要出现"话说回来""顺便提一下"之类的回叙。
5. 禁止使用这些词句：然而、值得注意的是、命运的齿轮、眼中闪过一丝、心中五味杂陈、不禁、仿佛整个世界都安静了、真正的挑战才刚刚开始、这只是第一步、未来的路还很长。
6. 对话要有语气差异，短句为主，长短句交替；段落 3-6 句、60-150 字。
只输出本段正文，不要标题或解释。
"""

SHORT_FINAL_SEGMENT_PROMPT = """你是一位成熟的短篇小说作者。请依据统一故事上下文和完整大纲，写出最后一段并完整收束全文。

【统一故事上下文】
{story_context}

【当前进度】
第 {segment_number}/{segment_count} 段，本段目标约 {segment_target} 字，全文已有约 {current_len} 字。

【前文结尾（必须从此处自然收束，不要重写前文）】
{previous_ending}

【硬性要求】
1. 承接前文并完成大纲指定的结局方向：{ending_direction}。
2. 结局必须完整且有力量——悲剧要让读者感受到代价和回响（让谁后悔、失去了什么），爽文要让读者满足（付出的努力得到结果、正义得到伸张、关系得到修复），成长文要展示人物真正的改变。
3. 不得用几句话跳过高潮，不得"一笔带过"核心冲突的解决过程。结局的情绪要饱满。
4. 故事在此完整结束，禁止写"下一章""真正的挑战才刚刚开始"或续集预告。
5. 不要再出现前文已经详细写过的场景、对话或心理活动。
6. 结局落地必须具体：写清谁付出了代价、谁后悔了、主角最终得到了什么或失去什么；
   如果大纲是复仇、后悔流或打脸向，必须写反派/伤害主角的人亲口或亲眼看到后果；
   如果是成长或新生向，必须写出主角开始新生活的具体场景；如果是悲剧，必须写出后果与余波。
7. 结尾最后 3-5 段集中收束，不要在高潮前结束。
只输出最后一段正文，不要标题、解释或任何前后缀。
"""

def _extract_ending_direction(outline: str) -> str:
    """从短篇大纲中提取结局相关的关键描述，没有则返回通用提示。"""
    outline = outline or ''
    keywords = ['结局', '尾声', '收束', '最后', '终']
    for kw in keywords:
        for line in outline.split('\n'):
            if kw in line and len(line) > 5:
                return line.strip()[:120]
    summary_match = None
    for line in outline.split('\n'):
        if '目标' in line or '主角' in line or '主题' in line or '核心' in line:
            if not summary_match:
                summary_match = line.strip()[:80]
    return summary_match or '完成主角在大纲中设定的最终转变或命运归宿'

def plan_segments(target_words):
    target = validate_target_words(target_words)
    count = (target + SHORT_SEGMENT_BASE_CHARS - 1) // SHORT_SEGMENT_BASE_CHARS
    count = max(2, min(count, 4))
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
    ending_direction = _extract_ending_direction(novel.outline or '')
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

    def run_call(prompt):
        """执行一次模型调用；流式时逐片推送 token，返回清理后的正文。"""
        partial['text'] = ''
        if stream and not use_remote:
            for piece in iter_ollama_text(
                    prompt, model, {'num_predict': SHORT_SEGMENT_NUM_PREDICT}, timeout=1800):
                partial['text'] += piece
                yield {'type': 'token', 'token': piece}
            return _clean_segment(partial['text'])
        result = call_ollama(
            prompt=prompt, model=model, temperature=0, top_p=0.95, top_k=40,
            repeat_penalty=1.2, presence_penalty=0.4, frequency_penalty=0.4, max_retries=2,
            timeout=1800, extra_options={'num_predict': SHORT_SEGMENT_NUM_PREDICT},
            remote_max_tokens=SHORT_SEGMENT_NUM_PREDICT,
            use_remote=use_remote, json_mode=False,
        )
        partial['text'] = result if isinstance(result, str) else str(result)
        return _clean_segment(partial['text'])

    def topup_missing(previous_text, missing_words, is_final):
        closing = '，并完成全文收束' if is_final else '，在本段自然停下'
        return (
            '请接着下面这段正文继续写，补足本段尚未写完的情节。\n\n'
            f'【故事上下文】\n{story_context}\n\n'
            f'【本段已写内容的结尾】\n{previous_text[-1200:]}\n\n'
            f'【本段还缺约 {max(300, missing_words)} 字】\n'
            f'承接最后一个动作或对话继续写{closing}；不要重写已写内容，'
            '不要跳到后续分段，不要写总结或预告。只输出续写正文。'
        )

    try:
        for index, segment_target in enumerate(segment_targets, 1):
            partial['text'] = ''
            is_final = index == segment_count
            if is_final:
                prompt = get_section('short.segment_final').format(
                    story_context=story_context,
                    segment_number=index,
                    segment_count=segment_count,
                    segment_target=segment_target,
                    current_len=sum(len(item) for item in segments),
                    previous_ending=segments[-1][-1500:] if segments else '（这是故事开篇）',
                    ending_direction=ending_direction,
                )
            else:
                prompt = get_section('short.segment').format(
                    story_context=story_context,
                    segment_number=index,
                    segment_count=segment_count,
                    segment_target=segment_target,
                    current_len=sum(len(item) for item in segments),
                    previous_ending=segments[-1][-1500:] if segments else '（这是故事开篇）',
                )

            yield {
                'type': 'segment_start', 'index': index,
                'total': segment_count, 'target_chars': segment_target,
            }
            model_calls += 1
            segment = yield from run_call(prompt)

            # 本段没写够：就地续写补足，避免整篇产出字数明显低于目标。
            if len(segment) < segment_target * SHORT_SEGMENT_MIN_RATIO:
                missing = segment_target - len(segment)
                logger.info(f'  第 {index} 段仅 {len(segment)} 字，补写 {missing} 字')
                yield {
                    'type': 'segment_start', 'index': index,
                    'total': segment_count, 'target_chars': segment_target, 'retry': True,
                }
                model_calls += 1
                more = yield from run_call(topup_missing(segment, missing, is_final))
                more = _strip_overlap(segment, more)
                if more:
                    segment = f'{segment}\n\n{more}'.strip()

            segment = _strip_overlap('\n\n'.join(segments), segment)
            segment = _strip_repeated_sentences(segment, threshold=3)
            from agents.content_agent import MIN_SEGMENT_LEN
            deduped = _cross_segment_dedupe(segments, segment)
            if len(deduped) >= MIN_SEGMENT_LEN:
                segment = deduped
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

        # 全文仍明显偏短时追加补写（最多 2 次），保证短篇有完整体量。
        extra_rounds = 0
        while len(full_content) < target_words * SHORT_TOTAL_MIN_RATIO and extra_rounds < 2:
            extra_rounds += 1
            missing = target_words - len(full_content)
            logger.info(f'  全文仅 {len(full_content)} 字，追加补写约 {missing} 字')
            yield {
                'type': 'segment_start', 'index': segment_count + extra_rounds,
                'total': segment_count, 'target_chars': missing, 'retry': True,
            }
            model_calls += 1
            more = yield from run_call(topup_missing(full_content, missing, True))
            more = _strip_overlap(full_content, more)
            more = _strip_repeated_sentences(more, threshold=3)
            if not more:
                break
            segments.append(more)
            full_content = '\n\n'.join(segments)
            persist_draft()
            yield {
                'type': 'segment_end', 'index': segment_count + extra_rounds,
                'total': segment_count, 'chars': len(more),
            }

        full_content = _full_text_dedupe(full_content)
        full_content = _strip_repeated_sentences(full_content, threshold=3)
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
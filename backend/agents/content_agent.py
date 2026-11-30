import re
import time

from services.ai_service import call_ollama, AIServiceError, iter_ollama_text
from models import Chapter, Volume, Novel
from config import db
from utils.memory import build_context_memory
from loguru import logger
from services.character_tracker import extract_and_update_characters
from services.summary_compression import extract_major_events
from services.skill_service import get_section, record_feedback
from services.genre_service import build_genre_rules
from services.cast_service import build_cast_rules

# 全章目标字数（按中文字符计）
TARGET_CHARS = 3000
TARGET_MIN = 2800
TARGET_MAX = 3800
# 续写时允许的最小有效片段（低于此值视为模型提前收尾）
MIN_SEGMENT_LEN = 300
# 模型调用硬上限（含首段与补写），防止无限续写
MAX_CALLS = 8
# 单次生成片段的最大 token 数（约 4000-5000 字，避免一次写满导致分段逻辑失效）
SEGMENT_NUM_PREDICT = 3000

# 统一的去 AI 味约束，首段与续写共用
ANTI_AI_RULES = """1. 以短句为主，长短句交替；每个自然段 3-6 句、60-150 字，句与句之间不要换行，段落之间空一行。
2. 只写发生的事，不写作者评论，不在段末抒情或总结。
3. 禁止出现这些词句：然而、值得注意的是、在这个充满变数的世界里、命运的齿轮、眼中闪过一丝、心中五味杂陈、不禁、仿佛整个世界都安静了、他知道这一切才刚刚开始、这只是第一步、真正的挑战才刚刚开始、真正的考验才刚刚开始、更大的挑战还在后面、未来的路还很长。
4. 对话要有语气差异和小动作，不要所有人都文绉绉。
5. 不用排比堆砌环境，不连续使用三个以上比喻。"""

FIRST_SEGMENT_PROMPT = """你是一位长期连载的男频小说作者，正在写第 {chapter_number} 章。请依据大纲写出本章开头部分。

【上下文记忆（必须参考，不能矛盾）】
{context_memory}

【章节大纲】
{chapter_outline}

【写作要求】
1. 本段写 1800-2400 字，全章目标约 {target_chars} 字。
2. 开场直接进入场景或动作，不复述上一章，不交代背景设定。
{anti_ai_rules}
8. 直接输出正文，不要标题、不要解释、不要用引号包裹。
9. 不要收尾，让故事停在一个可以继续的地方。
"""

CONTINUATION_PROMPT = """请接着上文继续写，从「续写起点」处自然接下去，不要重写、不要复述已有内容。

【写作要求】
1. 本次写 {min_words}-{max_words} 字。全章目标约 {target_chars} 字，当前已有约 {current_len} 字。
2. 承接最后一句的动作或对话，不要另起场景。
3. 保持人物说话方式与前文一致。
{anti_ai_rules}
7. 直接输出续写正文，不要解释、不要标题、不要「续写：」这类前缀。
8. 不要收尾，停在动作或对话中间。

◆◆◆前文最后一段◆◆◆
{previous_ending}
◆◆◆续写起点◆◆◆
"""

# 模型连续拒写时，改为按大纲补写一个尚未出现的场景
FILL_GAP_PROMPT = """本章还没写够字数，请补写一个本章尚未出现的新场景。

【本章大纲】
{chapter_outline}

【已写到】
{previous_ending}

【写作要求】
1. 本次写 {min_words}-{max_words} 字。
2. 场景必须与本章大纲相关，但人物、地点或冲突要与上文不同，不要接着上文最后一句硬续。
3. 只写这个新场景，写完后自然停下，不要总结全章，不要写结局。
{anti_ai_rules}
7. 直接输出正文，不要标题、不要解释。

◆◆◆补写起点◆◆◆
"""

# 高频 AI 腔检测规则
AI_STYLE_RULES = [
    (r'然而', '过渡词「然而」'),
    (r'值得注意的是', '「值得注意的是」'),
    (r'在这个充满变数的世界', '空泛世界观句'),
    (r'命运的齿轮', '陈词滥调'),
    (r'眼中闪过(一丝|一抹)?', '「眼中闪过…」'),
    (r'心中(不禁)?(五味杂陈|波澜起伏)', '心理描写套话'),
    (r'仿佛(整个)?世界都', '夸张比喻'),
    (r'他知道，?这一切', '总结式收束'),
    (r'不禁', '「不禁」'),
    (r'这一切(都)?(才)?刚刚开始', '总结式收束'),
    (r'这(只|仅仅)是(第一步|开始|开端)', '总结式收束'),
    (r'真正(的)?(挑战|考验|战斗|冒险|旅程)(才)?刚刚开始', '总结式收束'),
    (r'更大的(挑战|危机|考验|风暴).{0,12}(还在|等待|即将|刚刚)', '预告式空话'),
    (r'(未来|接下来|今后)的?路还很长', '总结式收束'),
    (r'新的(征程|旅程|篇章).{0,10}(开始|开启|展开)', '总结式收束'),
]

# 文风正例片段：用户可粘贴认可的范文（默认空，不注入）
STYLE_REFERENCE_DEFAULT = ''

# AI 腔定点重写：只改表达，不改剧情
STYLE_REWRITE_PROMPT = """请改写下面这段小说正文，去掉"AI 腔"，但情节与信息必须保持不变。

【必须保留】
- 情节顺序、人物动作、对话内容、关键信息一律不得改变
- 不要增加新情节、新人物、新设定
- 长度与原段落相差不超过 15%

【改写要求】
- 删除空泛过渡词、套话、总结式收束
- 把"仿佛 / 不禁 / 眼中闪过"等套话换成具体动作或细节
- 句式长短交错，避免连续排比和同构句
- 只输出改写后的段落，不要解释、不要引号、不要前后缀

【禁止出现的表达】
{ai_rules}

【原段落】
{paragraph}
"""


def _call_raw(prompt: str, model: str, use_remote: bool = False, timeout: int = 900) -> str:
    if use_remote:
        result = call_ollama(
            prompt=prompt,
            temperature=0,
            timeout=timeout,
            extra_options={"num_predict": SEGMENT_NUM_PREDICT},
            use_remote=True,
            json_mode=False
        )
        text = result if isinstance(result, str) else str(result)
        return text.strip()

    from utils.helpers import call_ollama_api
    from utils.deterministic import build_options, OLLAMA_REQUEST_FLAGS

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": build_options(model, prompt, {"num_predict": SEGMENT_NUM_PREDICT}),
        **OLLAMA_REQUEST_FLAGS,
    }

    result, err = call_ollama_api('/api/generate', method='POST', data=payload, timeout=timeout)
    if result is None:
        raise AIServiceError(f"模型调用失败: {err}")
    return result.get("response", "").strip()


def _clean_segment(text: str) -> str:
    text = text.strip()
    markers = ["```", "◆◆◆续写起点◆◆◆", "◆◆◆前文结尾◆◆◆"]
    for m in markers:
        text = text.replace(m, "")
    lines = text.split("\n")
    cleaned = []
    skip_prefixes = ("好的", "以下是", "这是一段", "当然", "我来", "让我", "```json",
                     "续写：", "续写:", "正文：", "正文:")
    for line in lines:
        stripped = line.strip()
        if not stripped:
            cleaned.append("")
            continue
        if any(stripped.startswith(p) for p in skip_prefixes):
            continue
        if stripped.startswith('"') and stripped.endswith('"'):
            stripped = stripped[1:-1]
        cleaned.append(stripped)
    return "\n".join(cleaned).strip()


def _strip_overlap(previous_text: str, new_text: str) -> str:
    """模型偶尔会把上文最后一段重写一遍，这里裁掉重复前缀。"""
    tail = previous_text[-200:]
    max_check = min(len(tail), len(new_text), 200)
    for size in range(max_check, 20, -1):
        if new_text[:size] == tail[-size:]:
            return new_text[size:].lstrip()
    return new_text


def _detect_ai_style(text: str) -> list:
    """检测常见 AI 腔，返回命中项与次数，供前端提示「建议改写」。"""
    warnings = []
    per_k = max(1.0, len(text) / 1000)
    for pattern, label in AI_STYLE_RULES:
        count = len(re.findall(pattern, text))
        if count:
            warnings.append({
                'issue': label,
                'count': count,
                'per_1000_chars': round(count / per_k, 2)
            })
    return warnings


def _rewrite_ai_style(text: str, model: str, use_remote: bool = False, max_rewrite: int = 2,
                      remote_max_tokens: int = None):
    """段落级 AI 腔定点重写：只改表达不改剧情，返回 (新文本, 重写段数)"""
    lines = text.split('\n')
    rewritten = 0
    for idx, line in enumerate(lines):
        if rewritten >= max_rewrite:
            break
        para = line.strip()
        if len(para) < 8:
            continue
        before_hits = sum(len(re.findall(pattern, para)) for pattern, _ in AI_STYLE_RULES)
        if not before_hits:
            continue
        prompt = get_section('content.style_rewrite').format(
            paragraph=para,
            ai_rules=get_section('content.anti_ai_rules'),
        )
        try:
            raw = call_ollama(
                prompt=prompt,
                model=model,
                temperature=0,
                max_retries=1,
                extra_options={"num_predict": max(512, min(2048, len(para) * 2))},
                remote_max_tokens=remote_max_tokens,
                json_mode=False,
                use_remote=use_remote,
            )
            new_text = (raw if isinstance(raw, str) else str(raw)).strip().strip('"“”')
        except Exception as e:
            logger.warning(f"AI 腔重写失败（保留原段）: {e}")
            continue
        if not new_text or not (0.5 * len(para) <= len(new_text) <= 1.8 * len(para)):
            continue
        after_hits = sum(len(re.findall(pattern, new_text)) for pattern, _ in AI_STYLE_RULES)
        if after_hits >= before_hits:
            continue
        lines[idx] = new_text
        rewritten += 1
        logger.info(f"  已定点重写第 {idx + 1} 段（{len(para)} -> {len(new_text)} 字）")
    return '\n'.join(lines), rewritten


def _gen_cliffhanger(content: str, model: str, use_remote: bool = False) -> str:
    prompt = f"""
请阅读以下小说章节的结尾，生成一个 20-50 字的章末悬念，暗示下一章可能发生的事。

【章节结尾】
{content[-800:]}

【要求】
只输出悬念文字本身，不要解释、不要引号、不要前缀。
"""
    try:
        result = call_ollama(
            prompt=prompt,
            model=model,
            temperature=0,
            max_retries=2,
            extra_options={"num_predict": 1024},
            json_mode=False,
            use_remote=use_remote
        )
        text = result if isinstance(result, str) else result.get("response", "")
        return text.strip()[:100]
    except Exception:
        return content[-80:].split("\n")[-1] if content else ""


def _build_pacing_rules(chapter, volume) -> str:
    """把整卷进度变成每段都必须遵守的硬约束，防止第一章写完整个大事件。"""
    last_chapter = Chapter.query.filter_by(volume_id=volume.id)\
        .order_by(Chapter.chapter_number.desc()).first()
    total = max(
        volume.planned_chapters or 0,
        chapter.chapter_number,
        last_chapter.chapter_number if last_chapter else 0,
        1,
    )
    current = chapter.chapter_number
    if current == 1 and total > 1:
        stage_rule = '本章是开篇，只能建立处境、触发事件并完成本章局部目标；不得解决本卷核心大事件。'
    elif current < total:
        stage_rule = '本章处于卷中推进段，只能完成一次尝试、遭遇、发现或付出代价；不得解决本卷核心大事件。'
    else:
        stage_rule = '本章是本卷末章，只可收束本卷大事件，不得收束全书主线；卷末保留下一卷的具体钩子。'
    return f"""【卷级节奏硬约束（必须执行）】
1. 当前是第{current}/{total}章。{stage_rule}
2. 只写本章章纲分配的事件，不得提前挪用后续章节路线，不得用几段话跳过本应多章展开的过程。
3. 章末停在章纲指定的具体悬念、正在发生的动作或未完成的对话上；禁止写作者总结、阶段感言或“真正挑战才开始”式预告。
4. 本章出现的问题、道具和人物变化必须来自已发生场景，不得凭空添加为下一章服务的说明。
"""


def iter_generate_content(chapter_id: int, model: str, use_remote: bool = False, stream: bool = True,
                          style_rewrite: bool = True):
    """生成章节正文，以事件形式产出，供 SSE 流式接口使用。

    事件类型：
      {'type': 'segment_start', 'index': n}
      {'type': 'token', 'token': '...'}                 # 仅 stream=True 且本地模型
      {'type': 'segment_end', 'index': n, 'chars': m}
      {'type': 'phase', 'phase': 'cliffhanger'|'saving'} # 收尾阶段提示
      {'type': 'done', 'done': True, 'result': {...}}
    生成、去 AI 腔检测、章末悬念、入库与角色提取流程与原来完全一致。
    """
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        raise ValueError("章节不存在")
    if not (chapter.outline or '').strip():
        raise ValueError('请先生成并保存本章章纲，再生成正文')

    volume = Volume.query.get(chapter.volume_id)
    if not volume:
        raise ValueError("卷不存在")

    novel = Novel.query.get(volume.novel_id)
    if not novel:
        raise ValueError("小说不存在")

    context_memory = build_context_memory(
        novel_id=novel.id,
        volume_id=volume.id,
        current_chapter_number=chapter.chapter_number
    )
    started_at = time.time()
    genre_rules = build_genre_rules(novel)
    cast_rules = build_cast_rules(novel)
    style_reference = get_section('style.reference').strip()
    pacing_rules = _build_pacing_rules(chapter, volume)

    segments = []
    draft_saved = {'versioned': False}

    def persist_draft():
        """每段结束增量落库：即使客户端断开/请求超时，已生成内容也不会丢失。

        状态先标为 draft，全部完成后再置 completed，避免把半章误标为已完成。
        """
        if not draft_saved['versioned']:
            if chapter.content:
                from utils.version_manager import save_version
                save_version(chapter, operation='generate_content')
            draft_saved['versioned'] = True
        chapter.content = "\n\n".join(segments)
        chapter.status = 'draft'
        db.session.commit()

    def produce(prompt, holder):
        """执行一次模型调用：本地流式时逐片产出 token，清理后的段落写入 holder。"""
        if stream and not use_remote:
            parts = []
            for piece in iter_ollama_text(
                    prompt, model, {"num_predict": SEGMENT_NUM_PREDICT}, timeout=900):
                parts.append(piece)
                yield {'type': 'token', 'token': piece}
            holder['text'] = _clean_segment(''.join(parts))
        else:
            holder['text'] = _clean_segment(_call_raw(prompt, model, use_remote=use_remote))

    logger.info(f"第 1 次生成正文首段 ({model})，目标全章约 {TARGET_CHARS} 字 ...")
    first_prompt = get_section('content.first_segment').format(
        chapter_number=chapter.chapter_number,
        context_memory=context_memory,
        chapter_outline=chapter.outline or "",
        target_chars=TARGET_CHARS,
        anti_ai_rules=get_section('content.anti_ai_rules'),
    )
    first_prompt += '\n\n' + pacing_rules
    if genre_rules:
        first_prompt += '\n\n' + genre_rules
    if cast_rules:
        first_prompt += '\n\n' + cast_rules
    if style_reference:
        first_prompt += '\n\n【文风参考（只模仿语感与句式，不得照抄情节/人名/设定）】\n' + style_reference
    yield {'type': 'segment_start', 'index': 1}
    holder = {}
    for event in produce(first_prompt, holder):
        yield event
    seg1 = holder['text']
    if not seg1:
        raise AIServiceError("模型未产出任何正文，已保留原有内容")
    segments.append(seg1)
    persist_draft()
    yield {'type': 'segment_end', 'index': 1, 'chars': len(seg1)}
    logger.info(f"  首段长度: {len(seg1)} 字符")

    segment_count = 1
    fail_rounds = 0
    while sum(len(s) for s in segments) < TARGET_MIN and segment_count < MAX_CALLS:
        current_len = sum(len(s) for s in segments)
        # 按剩余空间控制续写长度，避免一次性冲到 4000 字以上
        remaining = max(TARGET_MIN - current_len, MIN_SEGMENT_LEN)
        min_words = max(MIN_SEGMENT_LEN, min(remaining, 800))
        max_words = max(min_words, min(remaining + 300, TARGET_MAX - current_len + 200))
        last_ending = segments[-1][-300:] if segments[-1] else ""

        if fail_rounds == 0:
            logger.info(
                f"第 {segment_count + 1} 次续写 (当前 {current_len} 字，目标再加 {min_words}-{max_words}) ...")
            prompt = get_section('content.continuation').format(
                min_words=min_words,
                max_words=max_words,
                target_chars=TARGET_CHARS,
                current_len=current_len,
                anti_ai_rules=get_section('content.anti_ai_rules'),
                previous_ending=last_ending,
            )
        else:
            # 模型连续拒写时，改为按大纲补写一个尚未出现的新场景
            logger.info(
                f"第 {segment_count + 1} 次调用：按大纲补写新场景 (当前 {current_len} 字，目标 {min_words}-{max_words}) ...")
            prompt = get_section('content.fill_gap').format(
                chapter_outline=chapter.outline or "",
                previous_ending=last_ending,
                min_words=min_words,
                max_words=max_words,
                anti_ai_rules=get_section('content.anti_ai_rules'),
            )

        prompt += '\n\n' + pacing_rules
        if genre_rules:
            prompt += '\n\n' + genre_rules
        if cast_rules:
            prompt += '\n\n' + cast_rules
        if style_reference:
            prompt += '\n\n【文风参考（只模仿语感与句式，不得照抄情节/人名/设定）】\n' + style_reference

        yield {'type': 'segment_start', 'index': segment_count + 1}
        holder = {}
        for event in produce(prompt, holder):
            yield event
        next_seg = _strip_overlap("".join(segments), holder['text'])
        segment_count += 1

        if len(next_seg) < MIN_SEGMENT_LEN:
            fail_rounds += 1
            yield {'type': 'segment_end', 'index': segment_count, 'chars': len(next_seg), 'discarded': True}
            logger.warning(f"  片段过短 ({len(next_seg)} 字)，连续失败 {fail_rounds} 次")
            if fail_rounds >= 2:
                logger.warning("  连续两次未产出有效内容，停止续写")
                break
            continue

        segments.append(next_seg)
        fail_rounds = 0
        persist_draft()
        yield {'type': 'segment_end', 'index': segment_count, 'chars': len(next_seg)}
        logger.info(f"  新增 {len(next_seg)} 字符，总长 {sum(len(s) for s in segments)}")

    full_content = "\n\n".join(segments)
    if not full_content.strip():
        # 空正文绝不能覆盖已有内容
        raise AIServiceError("模型未产出任何正文，已保留原有内容")
    style_warnings = _detect_ai_style(full_content)
    rewritten_count = 0
    if style_rewrite and style_warnings:
        yield {'type': 'phase', 'phase': 'style_rewrite'}
        full_content, rewritten_count = _rewrite_ai_style(full_content, model, use_remote=use_remote)
        if rewritten_count:
            style_warnings = _detect_ai_style(full_content)
    logger.info(
        f"正文生成完成: {segment_count} 段, 共 {len(full_content)} 字, "
        f"AI 腔命中 {len(style_warnings)} 项, 定点重写 {rewritten_count} 段")

    yield {'type': 'phase', 'phase': 'cliffhanger'}
    cliffhanger = _gen_cliffhanger(full_content, model, use_remote=use_remote)
    yield {'type': 'phase', 'phase': 'saving'}
    try:
        # 覆盖已有正文前先留存版本，避免 AI 生成不可回退（增量落库时已存过则不重复）
        if not draft_saved['versioned'] and chapter.content:
            from utils.version_manager import save_version
            save_version(chapter, operation='generate_content')
        chapter.content = full_content
        chapter.cliffhanger = cliffhanger
        chapter.title = chapter.title or f"第{chapter.chapter_number}章"
        chapter.status = "completed"
        # 正文必须先独立提交。后续任何记忆提取失败都只能影响其自身。
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.exception(f"正文数据库提交失败: {e}")
        raise AIServiceError("正文保存失败，请刷新查看已保留的草稿后重试")

    record_feedback(
        'generate',
        novel_id=novel.id,
        chapter_id=chapter.id,
        section_key='content.first_segment',
        input_text=context_memory,
        output_text=full_content,
        word_count=len(full_content),
        duration_ms=int((time.time() - started_at) * 1000),
        self_check_warnings=style_warnings,
    )

    # 自动生成后续写作需要的上下文；每一步独立容错，失败不回滚正文或其他结果。
    yield {'type': 'phase', 'phase': 'memory'}
    from agents.summary_agent import generate_summary
    from agents.foreshadow_agent import extract_foreshadowings
    from models.novel import CharacterStateSnapshot, Item, Foreshadowing, MajorEvent
    postprocess_warnings = []
    postprocess_steps = [
        ('章节摘要', lambda: generate_summary(chapter.id, model, use_remote=use_remote)),
        ('角色与道具', lambda: extract_and_update_characters(chapter.id, model, use_remote=use_remote)),
        ('重大事件', lambda: extract_major_events(chapter.id, model, use_remote=use_remote)),
        ('伏笔', lambda: extract_foreshadowings(chapter.id, model, use_remote=use_remote)),
    ]
    for label, step in postprocess_steps:
        try:
            step()
        except Exception as e:
            db.session.rollback()
            logger.warning(f"{label}后处理失败（不影响正文）: {e}")
            postprocess_warnings.append(f'{label}未自动整理，可稍后重试')

    # 即使模型没有单独识别出伏笔，也保留本章已经写下的具体悬念，供下一章接续。
    try:
        current_chapter = Chapter.query.get(chapter.id)
        has_foreshadow = Foreshadowing.query.filter_by(chapter_id=current_chapter.id).first()
        hook = re.sub(r'^(章末悬念|悬念)\s*[:：]\s*', '', (current_chapter.cliffhanger or '').strip())
        if not has_foreshadow and hook:
            db.session.add(Foreshadowing(
                novel_id=novel.id,
                chapter_id=current_chapter.id,
                buried_chapter_number=current_chapter.chapter_number,
                description=f'第{current_chapter.chapter_number}章待续悬念：{hook}',
                importance='normal',
                status='pending',
            ))
            db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.warning(f"章末悬念沉淀失败（不影响正文）: {e}")
        postprocess_warnings.append('章末悬念未自动加入伏笔，可在伏笔页手动补充')

    current_chapter = Chapter.query.get(chapter.id)
    postprocess_summary = {
        'summary_saved': bool(current_chapter.detailed_summary),
        'character_states': CharacterStateSnapshot.query.filter_by(chapter_id=current_chapter.id).count(),
        'items': Item.query.filter_by(
            novel_id=novel.id, acquired_at_chapter=current_chapter.chapter_number).count(),
        'major_events': MajorEvent.query.filter_by(chapter_id=current_chapter.id).count(),
        'foreshadows': Foreshadowing.query.filter_by(chapter_id=current_chapter.id).count(),
    }

    next_chapter = Chapter.query.filter_by(
        volume_id=volume.id, chapter_number=chapter.chapter_number + 1).first()
    if not next_chapter:
        next_volume = Volume.query.filter_by(
            novel_id=novel.id, volume_number=volume.volume_number + 1).first()
        if next_volume:
            next_chapter = Chapter.query.filter_by(volume_id=next_volume.id)\
                .order_by(Chapter.chapter_number).first()

    yield {
        'type': 'done',
        'done': True,
        'result': {
            "title": chapter.title,
            "content": full_content,
            "word_count": len(full_content),
            "target_chars": TARGET_CHARS,
            "cliffhanger": cliffhanger,
            "segments": len(segments),
            "model_calls": segment_count,
            "style_warnings": style_warnings,
            "style_rewrite_applied": rewritten_count > 0,
            "style_rewrite_count": rewritten_count,
            "postprocess_warnings": postprocess_warnings,
            "postprocess_summary": postprocess_summary,
            "next_chapter_id": next_chapter.id if next_chapter else None,
            "next_chapter_number": (next_chapter.chapter_number if next_chapter else chapter.chapter_number + 1),
            "next_chapter_title": next_chapter.title if next_chapter else '',
        },
    }


def generate_content(chapter_id: int, model: str, use_remote: bool = False, style_rewrite: bool = True) -> dict:
    """非流式入口：消费生成器，返回最终结果（保持原有调用方行为不变）。"""
    result = None
    for event in iter_generate_content(chapter_id, model, use_remote=use_remote, stream=False,
                                       style_rewrite=style_rewrite):
        if event.get('type') == 'done':
            result = event['result']
    if result is None:
        raise AIServiceError("正文生成未产出结果")
    return result
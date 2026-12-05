import re

import time

from functools import lru_cache

from services.ai_service import call_ollama, AIServiceError, iter_ollama_text

from models import Chapter, Volume, Novel

from config import db

from utils.memory import build_context_memory

from loguru import logger

from services.character_tracker import extract_and_update_characters

from services.summary_compression import extract_major_events, refresh_volume_summary_if_complete

from services.skill_service import get_section, record_feedback

from services.genre_service import build_genre_rules

from services.cast_service import build_cast_rules

# 全章目标字数（按中文字符计）

TARGET_CHARS = 2700

TARGET_MIN = 2500

TARGET_MAX = 3400

# 续写时允许的最小有效片段（低于此值视为模型提前收尾）

MIN_SEGMENT_LEN = 300

# 模型调用硬上限（含首段与补写），防止无限续写

MAX_CALLS = 8

# 主循环因重复被丢弃而提前结束时，允许额外补写新场景的次数。

MAX_TOPUP_CALLS = 4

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

1. 本段写 2000-2600 字，全章目标约 {target_chars} 字。

2. 开场直接进入场景或动作，不复述上一章，不交代背景设定。

{anti_ai_rules}

8. 直接输出正文，不要标题、不要解释、不要用引号包裹。

9. 不要收尾，让故事停在一个可以继续的地方。

"""

CONTINUATION_PROMPT = """请接着上文继续写，从「续写起点」处自然接下去，不要重写、不要复述已有内容。

【本章章纲（尚未完成的部分必须在本段继续推进，不要遗漏）】

{chapter_outline}

【写作要求】

1. 本次写 {min_words}-{max_words} 字。全章目标约 {target_chars} 字，当前已有约 {current_len} 字。

2. 承接最后一句的动作或对话，不要另起场景。

3. 保持人物说话方式与前文一致。

4. 只写本章章纲里安排的情节，不要添加章纲外的人物、地点或事件。

5. 不要复述上文已经详细写过的场景、对话、心理活动。

{anti_ai_rules}

7. 直接输出续写正文，不要解释、不要标题、不要「续写：」这类前缀。

8. 不要收尾，停在动作或对话中间。

◆◆◆前文最后一段◆◆◆

{previous_ending}

◆◆◆续写起点◆◆◆

"""

FILL_GAP_PROMPT = """本章还没写够字数，请补写一个本章尚未出现的新场景。

【本章章纲（必须从中选取还没写到的部分来补写）】

{chapter_outline}

【已写到】

{previous_ending}

【写作要求】

1. 本次写 {min_words}-{max_words} 字。

2. 场景必须与本章章纲相关，但人物、地点或冲突要与上文不同，不要接着上文最后一句硬续。

3. 从章纲中挑一个还没展开的事件或人物互动来写。

4. 只写这个新场景，写完后自然停下，不要总结全章，不要写结局。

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

    (r'空气(仿佛|似乎)(都)?(凝固|安静了下来)', '空泛氛围句'),

    (r'时间(仿佛|似乎)(都)?(静止|停止)', '空泛氛围句'),

    (r'气息(变得)?(有些|十分)?(诡异|凝重|压抑)', '空泛氛围句'),

    (r'一种(莫名|难以言说|说不清)的(不安|恐惧|感觉)', '情绪套话'),

    (r'心中(不禁|不由)?(涌起|泛起|升起)一(阵|股)', '情绪套话'),

    (r'心头(猛地)?(一颤|一震|一紧)', '情绪套话'),

    (r'嘴角(勾起|扬起|浮现)一(抹|丝)', '表情套话'),

    (r'仿佛(在)?(诉说|低语|呢喃)', '空泛拟人'),

    (r'似乎(有|在)(什么|某种)', '空泛描写'),

    (r'宛如', '比喻套话'),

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

        # 远程调用不接受采样参数（统一由服务层固定），只传输出长度。
        # 不传 remote_max_tokens 时会被配置里的 max_tokens 截断，章节会明显偏短。
        result = call_ollama(

            prompt=prompt,

            temperature=0,

            timeout=timeout,

            remote_max_tokens=SEGMENT_NUM_PREDICT,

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

    """模型偶尔会把上文最后一段重写一遍，这里裁掉重复前缀（精确+近义双重检测）。"""

    tail = previous_text[-400:]

    if not tail or not new_text:

        return new_text

    max_check = min(len(tail), len(new_text), 400)

    for size in range(max_check, 20, -1):

        if new_text[:size] == tail[-size:]:

            stripped = new_text[size:].lstrip()

            if stripped:

                logger.info(f"  精确去重前缀 {size} 字")

                return stripped

    tail_norm = _normalize_for_overlap(tail[-200:])

    if tail_norm and len(tail_norm) > 30:

        for size in range(min(len(new_text), 300), 30, -1):

            head_norm = _normalize_for_overlap(new_text[:size])

            if len(head_norm) > 30 and (head_norm in tail_norm or tail_norm[:len(head_norm)] == head_norm):

                stripped = new_text[size:].lstrip()

                if stripped:

                    logger.info(f"  近义去重前缀 {size} 字")

                    return stripped

    return new_text

def _split_sentences(text: str) -> list:

    """把一段文字拆成规范化的句子列表（用于相似度比较）。"""

    if not text:

        return []

    sentences = re.split(r'(?<=[。！？!?…；;\n])', text)

    result = []

    for s in sentences:

        s = s.strip()

        if len(s) >= 3:

            result.append(_normalize_for_overlap(s))

    return result

def _jaccard_sentence_sim(text_a: str, text_b: str) -> float:

    """用句子集合 Jaccard 相似度衡量两段文字的近义程度。"""

    set_a = set(_split_sentences(text_a))

    set_b = set(_split_sentences(text_b))

    if not set_a or not set_b:

        return 0.0

    intersection = len(set_a & set_b)

    union = len(set_a | set_b)

    if union == 0:

        return 0.0

    return intersection / union

def _normalize_for_overlap(s: str) -> str:

    """把句子归一成比较形式：去标点、数字、多余空格。"""

    s = re.sub(r'[^\w\u4e00-\u9fff]', '', s)

    s = re.sub(r'\d+', '0', s)

    return s

def _fingerprint_para(para: str, window: int = 60) -> str:

    """段落指纹：归一化后取前 window 字，用于快速预筛重复。"""

    return _normalize_for_overlap(para)[:window]

@lru_cache(maxsize=256)
def _shingles(text: str, size: int = 12) -> set:

    """字符级 n-gram 集合，用于抓长句照抄与近义改写。"""

    normalized = _normalize_for_overlap(text)

    if len(normalized) < size:

        return set()

    return {normalized[i:i + size] for i in range(len(normalized) - size + 1)}

def _para_similarity_ok(new_para: str, existing_para: str) -> bool:

    """快速判断两段是否近义重复：指纹 → 长片段照抄 → 句子 Jaccard。"""

    fp_new = _fingerprint_para(new_para)

    fp_exist = _fingerprint_para(existing_para)

    if fp_new and fp_exist and (fp_new == fp_exist or fp_new[:40] == fp_exist[:40]):

        return True

    if min(len(new_para), len(existing_para)) >= 24:

        shared = _shingles(new_para) & _shingles(existing_para)

        # 共享 4 个以上 12 字片段，说明有大段文字被照抄/轻微改写
        if len(shared) >= 4:

            return True

    sim = _jaccard_sentence_sim(new_para, existing_para)

    return sim >= 0.5

def _strip_repeated_sentences(text: str, threshold: int = 2) -> str:

    """删除重复句：精确匹配出现 threshold 次以上 + 近义匹配。"""

    if not text:

        return text

    lines = text.split('\n')

    result = []

    seen_normalized = {}

    for line in lines:

        stripped = line.strip()

        if not stripped:

            result.append(line)

            continue

        sentences = re.split(r'(?<=[。！？!?…；;])', stripped)

        deduped = []

        for s in sentences:

            s_orig = s.strip()

            if not s_orig:

                continue

            s_norm = _normalize_for_overlap(s_orig)

            if not s_norm:

                continue

            prev_count = seen_normalized.get(s_norm, 0)

            if prev_count >= threshold:

                logger.debug(f"  跳过精确重复句: {s_orig[:40]}...")

                continue

            is_neardup = False

            for existing_norm, cnt in seen_normalized.items():

                if cnt < 1:

                    continue

                if len(existing_norm) > 10 and len(s_norm) > 10:

                    if existing_norm[:20] == s_norm[:20]:

                        is_neardup = True

                        break

                    overlap = len(set(existing_norm) & set(s_norm))

                    total = len(set(existing_norm) | set(s_norm))

                    if total > 0 and overlap / total > 0.7:

                        is_neardup = True

                        break

            if is_neardup:

                logger.debug(f"  跳过近义重复句: {s_orig[:40]}...")

                continue

            seen_normalized[s_norm] = prev_count + 1

            deduped.append(s)

        result.append(''.join(deduped))

    final = '\n'.join(result)

    if not final.strip():
        return text

    if len(final) < max(500, len(text) * 0.5):
        logger.warning(f"  句级去重后明显变短 ({len(final)} vs 原文 {len(text)})，丢弃重复句")

    return final

def _cross_segment_dedupe(existing: list, new_segment: str) -> str:

    """

    跨段去重：检查 new_segment 的每个段落是否和已有段落近义重复。

    使用指纹预筛 + Jaccard 相似度双重判断。取消 50 字最低限制。

    """

    if not new_segment or not existing:

        return new_segment

    existing_paras = []

    for seg in existing:

        for p in seg.split('\n\n'):

            p = p.strip()

            if p:

                existing_paras.append(p)

    if not existing_paras:

        return new_segment

    kept_paras = []

    for para in new_segment.split('\n\n'):

        p = para.strip()

        if not p:

            kept_paras.append(para)

            continue

        is_dup = False

        for ep in existing_paras:

            if _para_similarity_ok(p, ep):

                logger.warning(f"  跨段去重裁掉: {p[:40]}...")

                is_dup = True

                break

        if not is_dup:

            kept_paras.append(para)

    result = '\n\n'.join(kept_paras)

    if not result.strip():
        logger.warning("  跨段去重后无可用内容，保留原文")
        return new_segment

    return result

def _load_previous_chapter_texts(novel_id: int, volume_id: int, chapter_number: int,
                                 limit: int = 4) -> list:

    """取前面若干章已写正文，用于跨章去重与「禁止复用」约束。"""

    texts = []

    volume = Volume.query.get(volume_id)

    if not volume:
        return texts

    prev_same = Chapter.query.filter(
        Chapter.volume_id == volume_id,
        Chapter.chapter_number < chapter_number,
    ).order_by(Chapter.chapter_number.desc()).limit(limit).all()

    for ch in prev_same:
        if (ch.content or '').strip():
            texts.append(ch.content)

    if len(texts) < limit:
        prev_volume = Volume.query.filter(
            Volume.novel_id == novel_id,
            Volume.volume_number < volume.volume_number,
        ).order_by(Volume.volume_number.desc()).first()
        if prev_volume:
            extra = Chapter.query.filter_by(volume_id=prev_volume.id)\
                .order_by(Chapter.chapter_number.desc()).limit(limit - len(texts)).all()
            for ch in extra:
                if (ch.content or '').strip():
                    texts.append(ch.content)

    return texts


def _build_no_repeat_block(previous_texts: list, max_items: int = 18) -> str:

    """把上一章已写段落的开头列成硬性禁用清单，直接告诉模型不要复写。"""

    if not previous_texts:
        return ''

    items = []

    for prev in previous_texts:

        for para in re.split(r'\n+', prev):

            para = para.strip()

            if len(para) < 20:
                continue

            items.append(para[:24] + '……')

            if len(items) >= max_items:
                break

        if len(items) >= max_items:
            break

    if not items:
        return ''

    lines = [
        '【前面章节已经写过的段落开头（本章严禁复写、严禁重演这些场景与对话）】',
    ]

    lines.extend(f'- {item}' for item in items)

    lines.append('本章只能从章纲指定的新场景开始，若章纲要求同一地点，也必须写全新的动作与对话。')

    return '\n'.join(lines)


def _opening_head(text, n=12):
    """取正文开头第一段归一化后的前 n 字，用于跨章开头相似度比较。"""
    if not text:
        return ''
    paragraphs = [p for p in re.split(r'\n+', text.strip()) if p.strip()]
    first = paragraphs[0] if paragraphs else ''
    return _normalize_for_overlap(first)[:n]


_NEG_OPENING_RE = re.compile(r'^([\u4e00-\u9fff]{1,4})没有?')


def _neg_opening_stem(text):
    """提取开头的「主角名+没(有)」否定模板骨架，如『林默没等…』→『林默没』。

    用于抓『同一主角反复用「X 没/没有 + 动词」起手』的模板化开头
    （这类开头前 6 字往往不同，纯前缀比对抓不到）。
    """
    m = _NEG_OPENING_RE.match(_opening_head(text, 12))
    return m.group(1) + '没' if m else None


def _opening_too_similar(new_text, previous_texts):
    """新章开头若与前面任一章开头近似，判为模板化开头。

    近似判定：前 6 字相同 / 位置高度重合 / 共用「主角名+没」否定句式骨架。
    """
    head = _opening_head(new_text, 12)
    if len(head) < 6:
        return False
    new_stem = _neg_opening_stem(new_text)
    for prev in previous_texts:
        prev_head = _opening_head(prev, 12)
        if len(prev_head) < 6:
            continue
        if head[:6] == prev_head[:6]:
            return True
        common = sum(1 for i in range(min(len(head), len(prev_head)))
                     if head[i] == prev_head[i])
        if common >= min(len(head), len(prev_head)) - 2 and common >= 6:
            return True
        if new_stem and new_stem == _neg_opening_stem(prev):
            return True
    return False


_COUNTDOWN_HOOK_RE = re.compile(
    r'(分钟|秒|小时|点前|点钟|倒计时|指针|刻度|'
    r'第[一二三四五六七八九十百\d]+[声次步]|[一二三四五六七八九十百\d]+[声次步]|'
    r'剩下\s*\d|还剩\s*\d|\d+\s*(声|次|步|下))')


def _is_countdown_hook(text):
    return bool(text and _COUNTDOWN_HOOK_RE.search(text))


def _load_recent_cliffhangers(novel_id, volume_id, chapter_number, limit=3):
    """取前面若干章的章末钩子，用于约束本章钩子的多样性。"""
    hooks = []
    volume = Volume.query.get(volume_id)
    if not volume:
        return hooks
    prev = Chapter.query.filter(
        Chapter.volume_id == volume_id,
        Chapter.chapter_number < chapter_number,
    ).order_by(Chapter.chapter_number.desc()).limit(limit).all()
    for ch in prev:
        h = (ch.cliffhanger or '').strip()
        if h:
            hooks.append(h)
    if len(hooks) < limit:
        prev_volume = Volume.query.filter(
            Volume.novel_id == novel_id,
            Volume.volume_number < volume.volume_number,
        ).order_by(Volume.volume_number.desc()).first()
        if prev_volume:
            extra = Chapter.query.filter_by(volume_id=prev_volume.id)\
                .order_by(Chapter.chapter_number.desc()).limit(limit - len(hooks)).all()
            for ch in extra:
                h = (ch.cliffhanger or '').strip()
                if h:
                    hooks.append(h)
    return hooks


def _condense_if_overcap(content, model, use_remote=False):
    """正文显著超过 TARGET_MAX 时压缩一次到目标区间；失败则保留原文，绝不损坏正文。"""
    if len(content) <= int(TARGET_MAX * 1.08):
        return content, False
    prompt = (
        f"请把下面这章小说正文压缩到约 {TARGET_CHARS} 字（允许 {TARGET_MIN} 到 {TARGET_MAX} 字）。\n"
        "要求：只收紧冗余语句、合并重复描写，不得删除任何情节、人物动作、对话信息和章末悬念；"
        "开头与结尾的钩子必须原样保留。直接输出压缩后的完整正文，不要解释、不要标题。\n\n"
        f"【原文】\n{content}\n"
    )
    budget = max(2048, int(TARGET_CHARS * 1.6))
    try:
        raw = call_ollama(
            prompt=prompt, model=model, temperature=0, json_mode=False,
            use_remote=use_remote, max_retries=1,
            remote_max_tokens=budget, extra_options={"num_predict": budget},
        )
        new_text = (raw if isinstance(raw, str) else str(raw)).strip()
        if new_text and TARGET_MIN <= len(new_text) < len(content):
            logger.info(f"  超长正文已压缩 {len(content)} -> {len(new_text)} 字")
            return new_text, True
        logger.warning(f"  压缩结果不可用（{len(new_text) if new_text else 0} 字），保留原文")
    except Exception as e:
        logger.warning(f"  超长压缩失败（保留原文）: {e}")
    return content, False


def _cross_chapter_dedupe(text: str, previous_texts: list, keep_ratio: float = 0.55):
    """跨章去重：裁掉与已发布章节高度相似的段落。

    返回 (处理后的文本, 被裁掉的比例)。裁掉过多时说明模型在重演旧章节，
    调用方应据此触发一次重写。
    """

    if not text or not previous_texts:
        return text, 0.0, []

    prev_paras = []

    for content in previous_texts:
        for para in re.split(r'\n+', content):
            para = para.strip()

            if len(para) >= 20:
                prev_paras.append(para)

    if not prev_paras:
        return text, 0.0, []

    kept = []

    dropped = 0

    dropped_heads = []

    for para in re.split(r'\n+', text):
        p = para.strip()

        if not p:
            kept.append(para)

            continue

        is_dup = False

        for prev_para in prev_paras:
            if _para_similarity_ok(p, prev_para):
                logger.warning(f"  跨章去重裁掉: {p[:40]}...")

                is_dup = True

                break

        if is_dup:
            dropped += 1

            dropped_heads.append(p[:24])
        else:
            kept.append(para)

    result = '\n\n'.join(kept)

    total = max(1, len(re.split(r'\n+', text)))

    ratio = dropped / total

    # 不再用"裁得太狠就保留原文"兜底：保留原文会把整段重复原样存进正文。
    # 重复度过高的片段由调用方丢弃并重写（ratio >= 0.5 时不采用返回文本）。
    return result, ratio, dropped_heads


def _full_text_dedupe(text: str) -> str:

    """

    整章汇总后全文去重：段落间近义重复（指纹+Jaccard双重检测）。

    用于最终成文前的最后一击。

    """

    if not text or len(text) < 100:

        return text

    paras = [p.strip() for p in text.split('\n\n') if p.strip()]

    kept = []

    for para in paras:

        if not para:

            continue

        is_dup = False

        for kp in kept:

            if _para_similarity_ok(para, kp):

                logger.warning(f"  全文去重裁掉: {para[:40]}...")

                is_dup = True

                break

        if not is_dup:

            kept.append(para)

    final = '\n\n'.join(kept)

    if not final.strip():
        return text

    if len(final) < max(500, len(text) * 0.5):
        logger.warning(f"  全文去重后明显变短 ({len(final)} vs 原文 {len(text)})，丢弃重复段落")

    return final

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

        upper = max(1.8 * len(para), len(para) + 80)

        if not new_text or not (0.5 * len(para) <= len(new_text) <= upper):

            continue

        after_hits = sum(len(re.findall(pattern, new_text)) for pattern, _ in AI_STYLE_RULES)

        if after_hits >= before_hits:

            continue

        lines[idx] = new_text

        rewritten += 1

        logger.info(f"  已定点重写第 {idx + 1} 段（{len(para)} -> {len(new_text)} 字）")

    return '\n'.join(lines), rewritten

def _gen_cliffhanger(content: str, model: str, use_remote: bool = False,
                     recent_cliffhangers: list = None) -> str:
    recent = recent_cliffhangers or []
    recent_block = ''
    if recent:
        lines = ['\n【最近几章的章末钩子（本章禁止与之雷同，也禁止连续使用同一种类型）】']
        lines.extend(f'- {h[:50]}' for h in recent)
        recent_block = '\n'.join(lines)
    # 连续两章都用了倒计时/数字型钩子，本章强制换类型
    recent_countdown = [h for h in recent if _is_countdown_hook(h)]
    countdown_warn = ''
    if len(recent_countdown) >= 2:
        countdown_warn = (
            '\n\n【类型强制】最近两章已使用倒计时/数字型钩子，'
            '本章绝对禁止再出现时间、数字、第X声/次、指针、刻度等倒计时表达；'
            '请改用：突发危险、未完成的动作、新信息揭示、人物反问或场景异变。')

    def build_prompt():
        return f"""
请阅读以下小说章节的结尾，生成一个 20-50 字的章末悬念，暗示下一章可能发生的事。

【章节结尾】

{content[-800:]}

【要求】

只输出悬念文字本身，不要解释、不要引号、不要前缀。

1. 钩子必须来自本章已写出的具体动作/发现/危险，不得空泛总结。
2. 优先与最近几章的钩子类型错开：疑问、突发危险、未完成动作、新信息揭示、人物反问、场景异变要轮换使用。
{recent_block}{countdown_warn}
"""

    fallback = content[-80:].split("\n")[-1] if content else ""
    for attempt in range(3):
        try:
            result = call_ollama(
                prompt=build_prompt(),
                model=model,
                temperature=0,
                max_retries=2,
                extra_options={"num_predict": 1024},
                json_mode=False,
                use_remote=use_remote,
            )
            text = (result if isinstance(result, str) else result.get("response", "")).strip()[:100]
            if not text:
                continue
            # 连续倒计时型钩子已警告过，若仍产出则再试一次（最后一次接受）
            if attempt < 2 and len(recent_countdown) >= 2 and _is_countdown_hook(text):
                continue
            return text
        except Exception:
            return fallback
    return fallback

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

        current_chapter_number=chapter.chapter_number,

        mode='full',

    )

    lean_memory = build_context_memory(

        novel_id=novel.id,

        volume_id=volume.id,

        current_chapter_number=chapter.chapter_number,

        mode='lean',

    )

    started_at = time.time()

    genre_rules = build_genre_rules(novel)

    cast_rules = build_cast_rules(novel)

    style_reference = get_section('style.reference').strip()

    pacing_rules = _build_pacing_rules(chapter, volume)

    previous_texts = _load_previous_chapter_texts(novel.id, volume.id, chapter.chapter_number)

    no_repeat_block = _build_no_repeat_block(previous_texts)

    recent_cliffhangers = _load_recent_cliffhangers(novel.id, volume.id, chapter.chapter_number)
    forbidden_openings = [_opening_head(t, 14) for t in previous_texts if _opening_head(t, 14)]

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

    if no_repeat_block:
        first_prompt += '\n\n' + no_repeat_block

    if genre_rules:

        first_prompt += '\n\n' + genre_rules

    if cast_rules:

        first_prompt += '\n\n' + cast_rules

    if style_reference:

        first_prompt += '\n\n【文风参考（只模仿语感与句式，不得照抄情节/人名/设定）】\n' + style_reference

    if forbidden_openings:
        first_prompt += (
            '\n\n【开头句式多样性硬约束（必须执行）】\n'
            '本章开头的第一句话绝对不能与下列任何一章的开头雷同（包括近似改写）：\n'
            + '\n'.join(f'- {h}……' for h in forbidden_openings[:10])
            + '\n必须换一种完全不同的开场：换视角（环境/道具/他人/声音起手）、换动作、换句式，'
            '严禁再以「主角名+没/没有+动词」这类否定句起手。'
        )

    yield {'type': 'segment_start', 'index': 1}

    holder = {}

    for event in produce(first_prompt, holder):

        yield event

    seg1 = _strip_repeated_sentences(holder['text'], threshold=2)

    if not seg1:
        raise AIServiceError("模型未产出任何正文，已保留原有内容")

    # 首段是整章的主体，过去只在收尾时做跨章去重，模型照抄上一章时会被"保底"原样保存。
    # 这里对首段也做跨章去重，重复度偏高就带禁用清单重写。
    seg1_retries = 0

    while previous_texts and seg1_retries < 2:

        seg1, seg1_dup_ratio, seg1_dup_heads = _cross_chapter_dedupe(seg1, previous_texts)

        opening_dup = _opening_too_similar(seg1, previous_texts)

        if seg1_dup_ratio < 0.35 and len(seg1) >= MIN_SEGMENT_LEN and not opening_dup:
            break

        seg1_retries += 1

        reasons = []
        if seg1_dup_ratio >= 0.35:
            reasons.append(f"与前面章节重复度 {seg1_dup_ratio:.0%}")
        if opening_dup:
            reasons.append("开头句式与前面章节雷同")
        logger.warning(
            f"  开篇{'、'.join(reasons)}，第 {seg1_retries} 次重写开篇")

        retry_prompt = first_prompt + (
            '\n\n【严重警告】上一版开篇已被丢弃，原因：' + '；'.join(reasons) + '。'
            '\n以下内容/开头绝对禁止再出现：\n'
            + '\n'.join(f'- {head}……' for head in (seg1_dup_heads + forbidden_openings)[:12])
            + '\n必须从章纲指定的新场景、新动作、新对话写起，换一种完全不同的开场句式，'
            '不得重演前面章节的任何事件，也不得再用雷同的开头。'
        )

        holder = {}

        for event in produce(retry_prompt, holder):
            yield event

        candidate = _strip_repeated_sentences(holder['text'], threshold=2)

        if not candidate:
            break

        seg1 = candidate

    else:

        if previous_texts:

            seg1, _, _ = _cross_chapter_dedupe(seg1, previous_texts)

    if not seg1:
        raise AIServiceError("模型未产出任何正文，已保留原有内容")

    segments.append(seg1)

    persist_draft()

    yield {'type': 'segment_end', 'index': 1, 'chars': len(seg1)}

    logger.info(f"  首段长度: {len(seg1)} 字符")

    segment_count = 1

    fail_rounds = 0

    dup_retries = 0

    avoid_note = ''

    while sum(len(s) for s in segments) < TARGET_MIN and segment_count < MAX_CALLS:

        current_len = sum(len(s) for s in segments)

        # 按剩余空间控制续写长度，避免一次性冲到 4000 字以上；
        # 同时用 room_to_max 限制最后一段别把全章顶过 TARGET_MAX 太多。
        remaining = max(TARGET_MIN - current_len, MIN_SEGMENT_LEN)
        room_to_max = max(0, TARGET_MAX - current_len)
        min_words = max(MIN_SEGMENT_LEN, min(remaining, 800))
        max_words = max(min_words, min(remaining + 200, room_to_max + 120))

        last_ending = segments[-1][-300:] if segments[-1] else ""

        if fail_rounds == 0:

            logger.info(

                f"第 {segment_count + 1} 次续写 (当前 {current_len} 字，目标再加 {min_words}-{max_words}) ...")

            prompt = get_section('content.continuation').format(

                chapter_outline=chapter.outline or "",

                min_words=min_words,

                max_words=max_words,

                target_chars=TARGET_CHARS,

                current_len=current_len,

                anti_ai_rules=get_section('content.anti_ai_rules'),

                previous_ending=last_ending,

            )

        else:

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

        if no_repeat_block:
            prompt += '\n\n' + no_repeat_block

        if avoid_note:
            # 上一轮续写因重复上一章被删除，明确告知模型禁止再写哪些内容
            prompt += '\n\n' + avoid_note
            avoid_note = ''

        if genre_rules:

            prompt += '\n\n' + genre_rules

        if cast_rules:

            prompt += '\n\n' + cast_rules

        if style_reference:

            prompt += '\n\n【文风参考（只模仿语感与句式，不得照抄情节/人名/设定）】\n' + style_reference

        if lean_memory:

            prompt += '\n\n【之前发生过什么（严禁重复这些已写情节）】\n' + lean_memory

        yield {'type': 'segment_start', 'index': segment_count + 1}

        holder = {}

        for event in produce(prompt, holder):

            yield event

        next_seg = _strip_overlap("".join(segments), holder['text'])

        next_seg = _strip_repeated_sentences(next_seg, threshold=2)

        deduped = _cross_segment_dedupe(segments, next_seg)

        if len(deduped) >= MIN_SEGMENT_LEN:

            next_seg = deduped

        else:

            logger.warning(f"  跨段去重后片段过短 ({len(deduped)} 字)，保留原文 ({len(next_seg)} 字)")

        dup_ratio = 0.0

        if previous_texts:

            next_seg, dup_ratio, dup_heads = _cross_chapter_dedupe(next_seg, previous_texts)

            # 少量重复会导致拼接后语义跳断：宁可用一条新指令重写，也不保留被裁后残缺的段落
            if 0.2 <= dup_ratio < 0.5 and dup_retries < 2:

                dup_retries += 1

                avoid_note = (
                    '【上一轮续写因与前面的章节重复已被删除，以下内容禁止再出现】\n'
                    + '\n'.join(f'- {head}……' for head in dup_heads[:8])
                    + '\n请继续推进章纲中的下一个情节点，必须写全新的动作、场景和对话。'
                )

                segment_count += 1

                yield {'type': 'segment_end', 'index': segment_count, 'chars': 0, 'discarded': True}

                logger.warning(
                    f"  续写与前面章节重复 {dup_ratio:.0%}，已丢弃并要求重写新情节")

                continue

        segment_count += 1

        if dup_ratio >= 0.5 or len(next_seg) < MIN_SEGMENT_LEN:

            fail_rounds += 1

            yield {'type': 'segment_end', 'index': segment_count, 'chars': len(next_seg), 'discarded': True}

            logger.warning(
                f"  片段无效（长度 {len(next_seg)}，与前面章节重复度 {dup_ratio:.0%}），连续失败 {fail_rounds} 次")

            if fail_rounds >= 3:

                logger.warning("  连续多次未产出有效新内容，停止续写")

                break

            continue

        segments.append(next_seg)

        fail_rounds = 0

        persist_draft()

        yield {'type': 'segment_end', 'index': segment_count, 'chars': len(next_seg)}

        logger.info(f"  新增 {len(next_seg)} 字符，总长 {sum(len(s) for s in segments)}")

    # 主循环可能因为连续丢弃重复片段而提前结束，正文会明显短于目标。
    # 这里用独立预算补写：只补新场景，仍然走去重；补不进去就停止，绝不复用重复内容。
    topup_calls = 0

    while sum(len(s) for s in segments) < TARGET_MIN and topup_calls < MAX_TOPUP_CALLS:

        topup_calls += 1

        current_len = sum(len(s) for s in segments)

        need = max(TARGET_MIN - current_len, MIN_SEGMENT_LEN)

        min_words = max(MIN_SEGMENT_LEN, min(need, 900))

        max_words = min_words + 400

        written_heads = []

        for seg in segments:

            for para in re.split(r'\n+', seg):

                para = para.strip()

                if len(para) >= 20:

                    written_heads.append(para[:24] + '……')

        logger.info(
            f"补写第 {topup_calls} 次 (当前 {current_len} 字，目标再补 {min_words}-{max_words}) ...")

        topup_prompt = get_section('content.fill_gap').format(

            chapter_outline=chapter.outline or "",

            previous_ending=segments[-1][-300:] if segments else "",

            min_words=min_words,

            max_words=max_words,

            anti_ai_rules=get_section('content.anti_ai_rules'),

        )

        topup_prompt += '\n\n' + pacing_rules

        if written_heads:

            topup_prompt += (
                '\n\n【本章已经写过的内容，绝对不能重写】\n'
                + '\n'.join(f'- {head}' for head in written_heads[:16])
                + '\n必须写一个全新的场景：换地点、换人物互动、换冲突，写章纲里还没展开的部分。'
            )

        if previous_texts:

            topup_prompt += '\n\n' + no_repeat_block

        if genre_rules:

            topup_prompt += '\n\n' + genre_rules

        if cast_rules:

            topup_prompt += '\n\n' + cast_rules

        holder = {}

        for event in produce(topup_prompt, holder):

            yield event

        next_seg = _strip_overlap("".join(segments), holder['text'])

        next_seg = _strip_repeated_sentences(next_seg, threshold=2)

        next_seg = _cross_segment_dedupe(segments, next_seg)

        dup_ratio = 0.0

        if previous_texts:

            next_seg, dup_ratio, _ = _cross_chapter_dedupe(next_seg, previous_texts, keep_ratio=0.0)

        if dup_ratio >= 0.5 or len(next_seg) < MIN_SEGMENT_LEN:

            logger.warning(
                f"  补写内容不可用（长度 {len(next_seg)}，重复度 {dup_ratio:.0%}），停止补写")

            break

        segments.append(next_seg)

        persist_draft()

        logger.info(f"  补写新增 {len(next_seg)} 字，总长 {sum(len(s) for s in segments)}")

    if sum(len(s) for s in segments) < TARGET_MIN:

        logger.warning(
            f"  最终正文 {sum(len(s) for s in segments)} 字，仍低于目标 {TARGET_MIN} 字"
            f"（重复内容已丢弃，不会为凑字数保留雷同段落）")

    full_content = "\n\n".join(segments)

    if not full_content.strip():

        # 空正文绝不能覆盖已有内容

        raise AIServiceError("模型未产出任何正文，已保留原有内容")

    full_content = _full_text_dedupe(full_content)

    full_content = _strip_repeated_sentences(full_content, threshold=2)

    # 长度上限强制：首段可能写超 TARGET_MAX（曾出现单章 4282 字），超 8% 就压缩一次；
    # 压缩失败则保留原文，绝不损坏已生成正文。
    full_content, _condensed = _condense_if_overcap(full_content, model, use_remote=use_remote)
    if _condensed:
        full_content = _full_text_dedupe(full_content)

    if previous_texts:

        full_content, final_dup_ratio, _ = _cross_chapter_dedupe(full_content, previous_texts, keep_ratio=0.0)

        if final_dup_ratio >= 0.35:
            logger.warning(
                f"  整章与前面章节重复度 {final_dup_ratio:.0%}，已删除重复段落并保留剩余内容")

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

    cliffhanger = _gen_cliffhanger(full_content, model, use_remote=use_remote,
                                   recent_cliffhangers=recent_cliffhangers)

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

        # 整卷写完（所有章节都有正文与摘要）后自动重算卷摘要；未写满时守卫函数直接跳过。
        ('卷摘要', lambda: refresh_volume_summary_if_complete(volume.id, model, use_remote=use_remote)),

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
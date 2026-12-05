"""AI 味检测与一键去味。

检测基于可复现的文本特征（确定性、不随机）：
1. 强规则：套话收束、情绪套话、空泛氛围等，命中即扣分；
2. 弱规则：然而/不禁/缓缓这类本身正常的词，只有密度超标才算 AI 味；
3. 结构规则：段落长度过于均匀、段首重复、几乎没有对话；
4. 统计特征：句长波动、长句占比、六字片段重复率、段首连接词比例、
   「地」字副词密度、用字丰富度——这些指标比关键词更接近"文风指纹"。

去味复用正文生成里的段落级定点重写，只改表达不改剧情。
另有 analyze_ai_flavor：调用模型做句级诊断（确定性 temperature=0），
给出"像 AI 的具体句子 + 原因 + 改写示范"，补足纯规则的可解释性。
"""
import re
import statistics

from agents.content_agent import AI_STYLE_RULES, _rewrite_ai_style
from services.ai_service import call_ollama

# (正则, 展示名, 每千字阈值)：密度超过阈值才提示
DENSITY_RULES = [
    (r'然而', '过渡词「然而」', 0.6),
    (r'不禁', '「不禁」', 0.8),
    (r'不由得', '「不由得」', 0.8),
    (r'缓缓', '「缓缓」', 1.2),
    (r'轻轻', '「轻轻」', 1.2),
    (r'微微', '「微微」', 1.2),
    (r'淡淡', '「淡淡」', 1.0),
    (r'仿佛', '「仿佛」', 1.5),
    (r'似乎', '「似乎」', 1.5),
    (r'与此同时', '过渡词「与此同时」', 0.5),
]

SENTENCE_CONNECTORS = ('然而', '但是', '于是', '因此', '所以', '随后', '接着', '与此同时')

STRONG_SUGGESTIONS = {
    '总结式收束': '删掉“刚刚开始/路还很长”这类总结，改用具体动作或场景收尾。',
    '空泛氛围句': '把“空气凝固/时间静止”换成可感知的具体细节（声音、气味、温度）。',
    '情绪套话': '不要直接写“心中一紧/涌起一阵”，用动作、生理反应或对话体现情绪。',
    '表情套话': '“嘴角勾起一抹”已高度套路化，改成具体表情或直接写动作。',
    '空泛拟人': '“仿佛在诉说着什么”属于空转描写，删掉或改成实际信息。',
    '空泛描写': '“似乎有什么东西”这类模糊指代会让读者失去画面，写清是什么。',
    '比喻套话': '“宛如”是典型 AI 比喻句式，改用更口语、更具体的比喻或直接白描。',
    '陈词滥调': '“命运的齿轮”这类陈词建议删掉。',
}

DENSITY_SUGGESTIONS = '该词本身没问题，但密度明显偏高，建议抽掉一半，改用动作和细节。'


def _paragraphs(text):
    return [p.strip() for p in re.split(r'\n+', text) if p.strip()]


def _samples(text, pattern, limit=2, width=10):
    samples = []
    for match in re.finditer(pattern, text):
        start = max(0, match.start() - width)
        end = min(len(text), match.end() + width)
        snippet = text[start:end].replace('\n', ' ')
        samples.append(('…' if start > 0 else '') + snippet + ('…' if end < len(text) else ''))
        if len(samples) >= limit:
            break
    return samples


def check_ai_flavor(text):
    """返回 {score, grade, level, chars, hit_total, issues[], structural[]}"""
    text = text or ''
    chars = len(text)

    if chars < 120:
        return {
            'score': 100, 'grade': '内容过短', 'level': 'clean', 'chars': chars,
            'hit_total': 0, 'issues': [], 'structural': [],
        }

    issues = []
    deduction = 0.0

    for pattern, label in AI_STYLE_RULES:
        count = len(re.findall(pattern, text))
        if not count:
            continue
        deduction += min(2.5 * count, 12)
        issues.append({
            'label': label,
            'count': count,
            'per_1000_chars': round(count * 1000 / chars, 2),
            'samples': _samples(text, pattern),
            'suggestion': STRONG_SUGGESTIONS.get(label, '属于常见 AI 腔，建议改写为更具体的表达。'),
            'kind': 'strong',
        })

    for pattern, label, threshold in DENSITY_RULES:
        count = len(re.findall(pattern, text))
        if not count:
            continue
        per_1000 = count * 1000 / chars
        if per_1000 < threshold:
            continue
        deduction += min(1.2 * count, 8)
        issues.append({
            'label': label,
            'count': count,
            'per_1000_chars': round(per_1000, 2),
            'samples': _samples(text, pattern),
            'suggestion': DENSITY_SUGGESTIONS,
            'kind': 'density',
        })

    structural = _structural_checks(text)
    deduction += sum(item['penalty'] for item in structural)

    metrics = _stylometric_metrics(text)
    deduction += sum(item['penalty'] for item in metrics)

    issues.sort(key=lambda item: (-item['count'], item['label']))

    score = max(20, min(100, round(100 - deduction)))
    if not issues and not structural and not any(m['penalty'] for m in metrics):
        score = 100

    if score >= 85:
        grade, level = '干净', 'clean'
    elif score >= 70:
        grade, level = '轻微 AI 味', 'mild'
    elif score >= 50:
        grade, level = '明显 AI 味', 'obvious'
    else:
        grade, level = '重度 AI 味', 'heavy'

    return {
        'score': score,
        'grade': grade,
        'level': level,
        'chars': chars,
        'hit_total': sum(item['count'] for item in issues),
        'issues': issues,
        'structural': structural,
        'metrics': metrics,
    }


def _stylometric_metrics(text):
    """文风统计指标：只做确定性计算，用来解释"为什么像 AI"。"""
    metrics = []
    plain = re.sub(r'\s+', '', text)

    sentences = [s.strip() for s in re.split(r'[。！？!?…]+', text) if len(s.strip()) >= 4]
    if len(sentences) >= 12:
        lengths = [len(s) for s in sentences]
        mean = statistics.mean(lengths)
        cv = statistics.pstdev(lengths) / mean if mean else 0
        if mean >= 12 and cv < 0.28:
            metrics.append({
                'key': 'sentence_length',
                'label': '句长变化太小',
                'value': f'句长波动 {cv:.2f}',
                'penalty': 6,
                'verdict': f'{len(sentences)} 句平均 {int(mean)} 字，长短几乎没有变化',
                'suggestion': '真人写作会按情绪和节奏忽长忽短；把部分长句拆开、短句合并，制造呼吸感。',
            })
        long_ratio = sum(1 for length in lengths if length >= 60) / len(lengths)
        if long_ratio >= 0.5:
            metrics.append({
                'key': 'long_sentence',
                'label': '长句堆叠',
                'value': f'长句占比 {long_ratio * 100:.0f}%',
                'penalty': 4,
                'verdict': '超过一半的句子都在 60 字以上',
                'suggestion': '连续长句会让阅读失去节奏，紧张处改用短句、动作句。',
            })

    if len(plain) >= 400:
        gram = 6
        grams = [plain[i:i + gram] for i in range(0, len(plain) - gram + 1)]
        if grams:
            repeat_ratio = 1 - len(set(grams)) / len(grams)
            if repeat_ratio >= 0.08:
                metrics.append({
                    'key': 'ngram_repeat',
                    'label': '六字片段重复',
                    'value': f'重复率 {repeat_ratio * 100:.1f}%',
                    'penalty': 5,
                    'verdict': '相同字串反复出现，句子结构趋于模板化',
                    'suggestion': '检查重复的句式（如"他缓缓地……"），换主语、换语序或直接改写动作。',
                })

        unique_ratio = len(set(plain)) / len(plain)
        if len(plain) >= 800 and unique_ratio < 0.18:
            metrics.append({
                'key': 'vocabulary',
                'label': '用字重复',
                'value': f'用字丰富度 {unique_ratio * 100:.1f}%',
                'penalty': 5,
                'verdict': '整章用字范围偏窄，容易读起来单调',
                'suggestion': '增加具体名词、动作动词和感官细节，减少反复使用同一批形容词。',
            })

    if len(sentences) >= 10:
        connector_count = sum(
            1 for sentence in sentences if sentence.startswith(SENTENCE_CONNECTORS)
        )
        connector_ratio = connector_count / len(sentences)
        if connector_ratio >= 0.12:
            metrics.append({
                'key': 'connector_start',
                'label': '段首连接词过多',
                'value': f'连接词开头 {connector_ratio * 100:.0f}%',
                'penalty': 4,
                'verdict': f'{connector_count} 个句子以"然而/于是/因此"等开头',
                'suggestion': '删掉一半转折词，直接用动作或事件承接，行文会更利落。',
            })

    if len(plain) >= 600:
        adverb_per_1000 = len(re.findall(r'[\u4e00-\u9fa5]地', plain)) * 1000 / len(plain)
        if adverb_per_1000 >= 5:
            metrics.append({
                'key': 'adverb_di',
                'label': '「地」字副词偏多',
                'value': f'每千字 {adverb_per_1000:.1f} 次',
                'penalty': 4,
                'verdict': '大量"缓缓地/轻轻地/默默地"式状语',
                'suggestion': '把副词换成具体动作：不是"缓缓地站起来"，而是"扶着桌沿站起，膝盖发软"。',
            })

    return metrics


def _structural_checks(text):
    items = []
    paras = _paragraphs(text)

    if len(paras) >= 6:
        lengths = [len(p) for p in paras]
        mean = statistics.mean(lengths)
        if mean >= 30 and statistics.pstdev(lengths) / mean < 0.22:
            items.append({
                'label': '段落长度过于均匀',
                'penalty': 6,
                'detail': f'共 {len(paras)} 段，长度波动很小（均值 {int(mean)} 字）',
                'suggestion': 'AI 常把每段写成差不多长度；请有意安排长短段，紧张处用短句、铺陈处用长段。',
            })

    if len(paras) >= 6:
        prefixes = [p[:2] for p in paras if len(p) >= 2]
        repeated = [(prefix, prefixes.count(prefix)) for prefix in set(prefixes) if prefixes.count(prefix) >= 3]
        if repeated:
            prefix, count = max(repeated, key=lambda pair: pair[1])
            items.append({
                'label': '段首表达重复',
                'penalty': 5,
                'detail': f'有 {count} 段以「{prefix}」开头',
                'suggestion': '段首连续用相同主语或动作会显得机械，尝试换视角、换句式或以对话开头。',
            })

    if len(text) >= 1200:
        quoted = sum(len(item) for item in re.findall(r'“[^”]*”', text))
        if quoted / len(text) < 0.06:
            items.append({
                'label': '对话占比过低',
                'penalty': 4,
                'detail': f'对话占比约 {quoted * 100 // len(text)}%',
                'suggestion': '大段叙述容易读起来像说明文，适当用人物对话推进信息。',
            })

    return items


AI_ANALYSIS_SCHEMA = {
    'type': 'object',
    'required': ['verdict', 'score', 'samples'],
    'properties': {
        'verdict': {'type': 'string', 'minLength': 2, 'maxLength': 200},
        'score': {'type': 'integer'},
        'samples': {
            'type': 'array',
            'maxItems': 8,
            'items': {
                'type': 'object',
                'required': ['quote', 'reason', 'rewrite'],
                'properties': {
                    'quote': {'type': 'string', 'maxLength': 120},
                    'reason': {'type': 'string', 'maxLength': 150},
                    'rewrite': {'type': 'string', 'maxLength': 200},
                },
            },
        },
    },
}

AI_ANALYSIS_PROMPT = """你是中文小说编辑，专门识别"AI 写作腔"。请阅读下面的正文，找出最像 AI 写的句子。

【正文】
{content}

【判断依据（只用这些依据，不要空泛评价）】
1. 情绪是否直接说破（"心中一紧""涌起一阵"），而不是用动作或生理反应表现；
2. 是否用空泛氛围句凑字数（"空气仿佛凝固""时间静止了"）；
3. 比喻是否套路化（"宛如""像是……的缩影"）；
4. 句子结构是否雷同（连续的主谓宾短句、排比、对仗）；
5. 是否有总结式收束、金句式感慨；
6. 对话是否像解说而非真人说话。

【输出要求】
- verdict：一句话总体判断（不超过 60 字）；
- score：0-100，越高表示越像真人写的；
- samples：最多 6 条，每条给出 quote（原文原句，必须能在正文中找到）、reason（为什么像 AI，15 字以上）、rewrite（改写示范，保持原意）。

只输出 JSON，不要任何解释文字。"""


def analyze_ai_flavor(chapter, model, use_remote=False):
    """调用模型做句级诊断：返回总体判断、AI 相似度与"像 AI 的具体句子+原因+改写"。"""
    text = (chapter.content or '').strip()
    if len(text) < 120:
        raise ValueError('正文太短，至少 120 字才能做深度分析')

    prompt = AI_ANALYSIS_PROMPT.format(content=text[:6000])
    result = call_ollama(
        prompt=prompt,
        schema=AI_ANALYSIS_SCHEMA,
        model=model,
        temperature=0,
        max_retries=2,
        use_remote=use_remote,
        lenient=True,
    )

    if not isinstance(result, dict):
        raise ValueError('模型返回的分析结果格式不正确，请重试')

    try:
        ai_score = int(float(result.get('score', 0)))
    except (TypeError, ValueError):
        ai_score = 0
    ai_score = max(0, min(100, ai_score))

    samples = []
    for item in result.get('samples') or []:
        if not isinstance(item, dict):
            continue
        quote = str(item.get('quote', '') or '').strip()
        reason = str(item.get('reason', '') or '').strip()
        rewrite = str(item.get('rewrite', '') or '').strip()
        if not quote:
            continue
        samples.append({
            'quote': quote[:120],
            'reason': reason[:150],
            'rewrite': rewrite[:200],
            'matched': quote in text,
        })

    return {
        'verdict': str(result.get('verdict', '') or '').strip()[:200],
        'score': ai_score,
        'samples': samples[:8],
    }


def fix_ai_flavor(chapter, model, use_remote=False, max_rounds=2, max_paragraphs=8):
    """段落级定点重写去味；返回修复前后的检测结果，由调用方负责入库。"""
    before = check_ai_flavor(chapter.content or '')
    text = chapter.content or ''
    rewritten = 0
    after = before

    for _ in range(max_rounds):
        if after['score'] >= 85:
            break
        new_text, count = _rewrite_ai_style(
            text, model, use_remote=use_remote,
            max_rewrite=max_paragraphs, remote_max_tokens=2048,
        )
        if not count or len(new_text) < len(text) * 0.6:
            break
        text = new_text
        rewritten += count
        after = check_ai_flavor(text)

    return {
        'content': text,
        'rewritten': rewritten,
        'before': before,
        'after': after,
        'changed': rewritten > 0 and text != (chapter.content or ''),
    }

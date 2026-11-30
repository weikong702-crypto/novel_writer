"""AI 味检测与一键去味。

检测完全基于规则（确定性、可复现），分两类：
1. 强规则：套话收束、情绪套话、空泛氛围等，命中即扣分；
2. 弱规则：然而/不禁/缓缓这类本身正常的词，只有密度超标才算 AI 味；
3. 结构规则：段落长度过于均匀、段首重复、几乎没有对话。

去味复用正文生成里的段落级定点重写，只改表达不改剧情。
"""
import re
import statistics

from agents.content_agent import AI_STYLE_RULES, _rewrite_ai_style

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

    issues.sort(key=lambda item: (-item['count'], item['label']))

    score = max(20, min(100, round(100 - deduction)))
    if not issues and not structural:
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
    }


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

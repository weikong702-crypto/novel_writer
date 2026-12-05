import difflib
import json
import re

from models import Chapter, Volume, Novel
from services.ai_service import AIServiceError, call_ollama
from services.skill_service import get_section
from utils.memory import build_context_memory
from loguru import logger

CONSISTENCY_SCHEMA = {
    "type": "object",
    "required": ["has_issues", "issues"],
    "properties": {
        "has_issues": {"type": "boolean", "description": "是否发现问题"},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["severity", "description", "suggested_fix"],
                "properties": {
                    "severity": {"type": "string", "enum": ["critical", "warning", "note"]},
                    "category": {"type": "string", "enum": ["character", "setting", "timeline", "name", "event"]},
                    "description": {"type": "string", "minLength": 3, "maxLength": 200},
                    "location": {"type": "string", "maxLength": 100},
                    "original_text": {"type": "string", "maxLength": 200},
                    "suggested_fix": {"type": "string", "minLength": 3, "maxLength": 300},
                },
            },
        },
    },
}

CONSISTENCY_PROMPT = """请严格检查下面这段小说正文，找出前后矛盾、设定冲突、人物姓名错误、时间线问题或情节不合理之处。

【上下文记忆（所有问题必须参照此来判断）】
{context_memory}

【本章正文】
{chapter_content}

【检查规则】
1. 只报告真正和上下文记忆矛盾的问题，不要报告"可能的风格问题"或"可优化的表达"。
2. 姓名错误（比如上一章叫"林晓"这一章突然叫"林小"）属于 critical。
3. 设定冲突（比如明确说过主角不会武功这一章又让他一剑制敌）属于 critical。
4. 时间线跳跃（同一天上午的事发现在下午又回去了）属于 critical。
5. 只返回最多 5 个问题，按严重程度排序。
6. 如果没有明显问题，has_issues=false，issues 为空数组。

【输出格式】（严格按此结构，只输出 JSON）
{{"has_issues": false, "issues": [{{"severity": "critical|warning|note", "category": "character|setting|timeline|name|event", "description": "问题描述", "location": "所在段落或位置", "original_text": "原文片段", "suggested_fix": "修改建议"}}]}}

直接输出 JSON，不要任何解释文字。"""


def check_chapter_consistency(chapter_id: int, model: str, use_remote: bool = False) -> dict:
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        raise ValueError("章节不存在")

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

    prompt = get_section('consistency.check').format(
        context_memory=context_memory,
        chapter_content=chapter.content or ''
    )

    try:
        try:
            result = call_ollama(
                prompt=prompt,
                schema=CONSISTENCY_SCHEMA,
                model=model,
                temperature=0,
                max_retries=2,
                use_remote=use_remote,
                lenient=True
            )
        except AIServiceError as exc:
            # 只有模型完全没给 JSON 时才再要一次；远程 API 不重试，避免额外计费。
            if use_remote or 'JSON' not in str(exc):
                raise
            logger.warning(f"一致性检查严格格式校验失败，改用宽松模式重试: {exc}")
            result = call_ollama(
                prompt=f"{prompt}\n\n【再次提醒】只输出一个 JSON 对象，包含 has_issues 与 issues 两个字段，不要输出解释文字。",
                schema=None,
                model=model,
                temperature=0,
                max_retries=2,
                use_remote=use_remote
            )
        if isinstance(result, list):
            result = {'has_issues': bool(result), 'issues': result}
        if not isinstance(result, dict):
            raise ValueError(f"AI 未返回 JSON 对象（返回了 {type(result).__name__}）")
        raw_issues = result.get('issues', [])
        if not isinstance(raw_issues, list):
            logger.warning(f"一致性检查 issues 字段类型异常: {type(raw_issues).__name__}，强制降级为空数组")
            raw_issues = []
        cleaned_issues = []
        for idx, it in enumerate(raw_issues):
            if not isinstance(it, dict):
                logger.warning(f"一致性检查 issues[{idx}] 不是对象，跳过: {type(it).__name__}")
                continue
            severity = str(it.get('severity', 'note') or 'note')
            category = str(it.get('category', '') or '')
            cleaned_issues.append({
                "severity": severity if severity in ('critical', 'warning', 'note') else 'note',
                "category": category if category in ('character', 'setting', 'timeline', 'name', 'event') else '',
                "description": str(it.get('description', '') or '')[:200],
                "location": str(it.get('location', '') or '')[:100],
                "original_text": str(it.get('original_text', '') or '')[:200],
                "suggested_fix": str(it.get('suggested_fix', '') or '')[:300],
            })
        has_issues_raw = result.get('has_issues')
        if isinstance(has_issues_raw, bool):
            has_issues = has_issues_raw
        elif isinstance(has_issues_raw, str):
            has_issues = has_issues_raw.strip().lower() in ('true', '1', 'yes', '是', '有')
        else:
            has_issues = bool(cleaned_issues)
        if cleaned_issues and not has_issues:
            has_issues = True
        return {
            "has_issues": has_issues,
            "issues": cleaned_issues,
            "chapter_id": chapter_id,
            "status": "checked"
        }
    except Exception as e:
        logger.error(f"一致性检查失败: {e}")
        raise ValueError(f"AI 一致性检查失败: {str(e)}") from e


FIX_PROMPT = """请根据给出的修复建议，修改小说正文中的对应段落。

【原文完整内容】
{full_content}

【问题描述】
{issue_description}

【建议修复】
{suggested_fix}

【要求】
1. 只修改与该问题相关的那一小段文字（通常 1-3 句），其余内容原样保留。
2. 修复后的文字必须自然融入上下文，语气、节奏与原文一致。
3. 直接输出修复后的完整正文，不需要解释或前后缀。"""


PATCH_PROMPT = """请修改下面这段小说原文中与问题相关的部分。

【原文片段】
{original_text}

【问题描述】
{issue_description}

【建议修复】
{suggested_fix}

【要求】
1. 只输出修改后的这一段文字本身，不要输出整章正文。
2. 不要解释、不要加引号、不要输出 JSON、不要使用 Markdown 代码块。
3. 保持原文语气和情节不变，只修正问题。"""


def _clean_patch_output(text: str) -> str:
    """清理模型可能附带的代码块、前缀和成对引号"""
    cleaned = (text or '').strip()
    fence = re.match(r'^```[a-zA-Z]*\s*([\s\S]*?)\s*```$', cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    cleaned = re.sub(r'^(修改后(的)?(内容|段落|文字|片段)?\s*[:：]\s*)', '', cleaned)
    if len(cleaned) >= 2 and cleaned[0] == '“' and cleaned[-1] == '”':
        cleaned = cleaned[1:-1].strip()
    if len(cleaned) >= 2 and cleaned[0] == '"' and cleaned[-1] == '"':
        cleaned = cleaned[1:-1].strip()
    return cleaned.strip()


def _squash_with_map(text: str):
    """去掉空白与引号，并记录每个字符在原文中的下标，用于宽松定位。"""
    chars = []
    mapping = []
    drop = set(' \t\r\n“”"\'‘’「」『』')
    for idx, ch in enumerate(text or ''):
        if ch in drop:
            continue
        chars.append(ch)
        mapping.append(idx)
    return ''.join(chars), mapping


def _locate_anchor(original_text: str, content: str) -> str:
    """定位问题对应的原文片段：先精确匹配，再忽略空白/引号匹配，最后用首尾锚点夹出区间。"""
    original_text = (original_text or '').strip()
    if len(original_text) < 8 or not content:
        return ''
    if original_text in content:
        return original_text

    squashed_content, mapping = _squash_with_map(content)
    target = _squash_with_map(original_text)[0]
    if len(target) < 8:
        return ''
    pos = squashed_content.find(target)
    if pos >= 0:
        return content[mapping[pos]:mapping[pos + len(target) - 1] + 1]

    if len(target) >= 24:
        head, tail = target[:12], target[-12:]
        start = squashed_content.find(head)
        if start >= 0:
            end = squashed_content.find(tail, start + len(head))
            if end >= 0:
                return content[mapping[start]:mapping[end + len(tail) - 1] + 1]
    return ''


def _splice_partial(content: str, partial: str):
    """模型只返回局部片段时，用最长公共片段对齐，把片段拼回原文对应位置。"""
    partial = (partial or '').strip()
    if len(partial) < 20 or not content:
        return None
    if partial in content:
        return content

    matcher = difflib.SequenceMatcher(None, content, partial, autojunk=False)
    blocks = [b for b in matcher.get_matching_blocks() if b.size >= 6]
    if not blocks:
        return None
    matched = sum(b.size for b in blocks)
    if matched < min(len(partial) * 0.3, 30):
        return None

    start = blocks[0].a
    end = blocks[-1].a + blocks[-1].size
    spliced = content[:start] + partial + content[end:]
    if len(spliced) < len(content) * 0.6 or len(spliced) > len(content) * 1.8:
        return None
    return spliced


def apply_consistency_fix(chapter_id: int, issue_description: str, suggested_fix: str,
                          model: str, use_remote: bool = False, original_text: str = '') -> dict:
    chapter = Chapter.query.get(chapter_id)
    if not chapter or not chapter.content:
        raise ValueError("章节不存在或尚无正文")

    chapter_content = chapter.content
    anchor = _locate_anchor(original_text, chapter_content)

    # 小模型经常只返回被修改的那一小段，优先走"片段替换"模式：
    # 让模型只输出修改后的片段，再精确替换原文中的对应片段。
    if len(anchor) >= 8:
        patch_prompt = PATCH_PROMPT.format(
            original_text=anchor,
            issue_description=issue_description,
            suggested_fix=suggested_fix,
        )
        try:
            patch = call_ollama(
                prompt=patch_prompt, model=model, temperature=0, max_retries=2,
                timeout=600, use_remote=use_remote, json_mode=False,
                remote_max_tokens=1500,
            )
            patch_text = _clean_patch_output(patch)
            if (patch_text and patch_text != anchor
                    and not patch_text.lstrip().startswith(('{', '['))
                    and len(patch_text) <= max(len(anchor) * 4, 400)):
                new_content = chapter_content.replace(anchor, patch_text, 1)
                return {
                    "new_content": new_content,
                    "chapter_id": chapter_id,
                    "mode": "patch",
                    "replaced_text": anchor,
                }
            logger.warning('片段修复输出不可用，回退为整章修复模式')
        except Exception as exc:
            logger.warning(f'片段修复失败，回退为整章修复模式: {exc}')

    prompt = get_section('consistency.fix').format(
        full_content=chapter.content,
        issue_description=issue_description,
        suggested_fix=suggested_fix
    )

    try:
        result = call_ollama(
            prompt=prompt, model=model, temperature=0, max_retries=2,
            timeout=600, use_remote=use_remote, json_mode=False,
            remote_max_tokens=4000,
        )
        new_content = _clean_fix_output(result)
        if len(new_content) < len(chapter.content) * 0.7:
            spliced = _splice_partial(chapter_content, new_content)
            if spliced:
                return {"new_content": spliced, "chapter_id": chapter_id, "mode": "patch"}
            # 本地模型第一次可能只返回片段；追加明确要求后补一次（远程不重试，节省额度）
            if not use_remote:
                retry_prompt = (
                    f"{prompt}\n\n【上次输出不完整】你只返回了局部片段。"
                    f"请重新输出修复后的【完整正文】，必须包含全部原文内容，不要只给修改的句子。"
                )
                result = call_ollama(
                    prompt=retry_prompt, model=model, temperature=0, max_retries=2,
                    timeout=600, use_remote=False, json_mode=False,
                )
                new_content = _clean_fix_output(result)
                if len(new_content) < len(chapter.content) * 0.7:
                    spliced = _splice_partial(chapter_content, new_content)
                    if spliced:
                        return {"new_content": spliced, "chapter_id": chapter_id, "mode": "patch"}
        if len(new_content) < len(chapter.content) * 0.7:
            raise ValueError("AI 只返回了局部片段且无法定位回原文，修复已拒绝，请重试")
        if len(new_content) > len(chapter.content) * 1.5:
            raise ValueError("AI 返回内容异常，修复已拒绝")
        return {"new_content": new_content, "chapter_id": chapter_id, "mode": "full"}
    except ValueError:
        raise
    except Exception as e:
        logger.error(f"一致性修复失败: {e}")
        raise ValueError(f"修复失败: {str(e)}")


def _clean_fix_output(result) -> str:
    text = result.strip() if isinstance(result, str) else str(result).strip()
    fence = re.match(r'^```[a-zA-Z]*\s*([\s\S]*?)\s*```$', text)
    if fence:
        text = fence.group(1).strip()
    return text
import json

from models import Chapter, Volume, Novel
from services.ai_service import call_ollama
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
        result = call_ollama(
            prompt=prompt,
            schema=CONSISTENCY_SCHEMA,
            model=model,
            temperature=0,
            max_retries=2,
            use_remote=use_remote
        )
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
            cleaned_issues.append({
                "severity": str(it.get('severity', 'note') or 'note'),
                "category": str(it.get('category', '') or ''),
                "description": str(it.get('description', '') or '')[:200],
                "location": str(it.get('location', '') or '')[:100],
                "original_text": str(it.get('original_text', '') or '')[:200],
                "suggested_fix": str(it.get('suggested_fix', '') or '')[:300],
            })
        has_issues_raw = result.get('has_issues')
        has_issues = bool(has_issues_raw) if isinstance(has_issues_raw, bool) else bool(cleaned_issues)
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


def apply_consistency_fix(chapter_id: int, issue_description: str, suggested_fix: str,
                          model: str, use_remote: bool = False) -> dict:
    chapter = Chapter.query.get(chapter_id)
    if not chapter or not chapter.content:
        raise ValueError("章节不存在或尚无正文")

    prompt = get_section('consistency.fix').format(
        full_content=chapter.content,
        issue_description=issue_description,
        suggested_fix=suggested_fix
    )

    try:
        result = call_ollama(
            prompt=prompt, model=model, temperature=0, max_retries=2,
            timeout=600, use_remote=use_remote, json_mode=False,
        )
        new_content = result.strip() if isinstance(result, str) else str(result).strip()
        if len(new_content) < len(chapter.content) * 0.7:
            raise ValueError("AI 只返回了局部片段，未覆盖完整正文，修复已拒绝，请重试")
        if len(new_content) > len(chapter.content) * 1.5:
            raise ValueError("AI 返回内容异常，修复已拒绝")
        return {"new_content": new_content, "chapter_id": chapter_id}
    except Exception as e:
        logger.error(f"一致性修复失败: {e}")
        raise ValueError(f"修复失败: {str(e)}")
import json
import time

from services.ai_service import call_ollama
from services.skill_service import get_section, record_feedback
from agents.schemas import SUMMARY_SCHEMA
from models import Chapter
from config import db

# 摘要生成提示词模板
GENERATE_SUMMARY_PROMPT = """
你是一位专业的小说摘要撰写师。请根据以下章节内容，生成三种不同长度的摘要。

【章节内容】
{chapter_content}

【要求】
1. detailed_summary：详细摘要，300-500字，涵盖本章主要情节、人物互动、关键对话、情感变化。
2. medium_summary：中等摘要，100-200字，提炼核心事件和转折点。
3. condensed_summary：精简摘要，一句话概括本章主要内容，20-50字。

【输出格式要求】
你必须严格按照下面的 JSON Schema 输出，只输出 JSON，不要任何额外文字。
"""

OUTPUT_CONSTRAINT = """

    【输出格式强制要求】
    1. 只输出一个合法的JSON对象，不允许任何解释性文字。
    2. 不允许使用Markdown代码块包裹。
    3. 所有字符串使用双引号。
    4. 不允许注释、尾随逗号。
    5. 字段缺失时填空字符串""。
    6. 输出以 { 开头，以 } 结尾。
"""

def generate_summary(chapter_id: int, model: str, use_remote: bool = False) -> dict:
    """
    为指定章节生成三种摘要，并保存到数据库
    """
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        raise ValueError("章节不存在")

    if not chapter.content:
        raise ValueError("章节正文为空，请先生成正文")

    template_data = {
        "chapter_content": chapter.content
    }

    prompt = get_section('summary.chapter').format(**template_data)
    prompt += get_section('summary.output_constraint')

    started_at = time.time()
    result = call_ollama(
        prompt=prompt,
        schema=SUMMARY_SCHEMA,
        model=model,
        temperature=0,
        max_retries=2,
        use_remote=use_remote
    )

    # 保存摘要到数据库
    chapter.detailed_summary = result.get("detailed_summary", "")
    chapter.medium_summary = result.get("medium_summary", "")
    chapter.condensed_summary = result.get("condensed_summary", "")
    db.session.commit()
    output_text = json.dumps(result, ensure_ascii=False)
    record_feedback(
        'generate',
        novel_id=chapter.volume.novel_id,
        chapter_id=chapter.id,
        section_key='summary.chapter',
        input_text=(chapter.content or '')[:2000],
        output_text=output_text,
        word_count=len(chapter.content or ''),
        duration_ms=int((time.time() - started_at) * 1000),
    )

    return result
from models import Chapter, Volume, Novel
from services.ai_service import call_ollama
from utils.memory import build_context_memory
from loguru import logger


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

    prompt = f"""
请检查下面这段小说正文是否存在前后矛盾（人物姓名错误、设定冲突、情节不合理、人物突然消失等）。

【上下文记忆】
{context_memory}

【本章正文】
{chapter.content or ''}

【要求】
如果有问题，列出前 3 个最严重的一致性问题，每个问题用一句话描述。
如果没有明显问题，只返回 "OK"。
直接输出检查结果，不要解释。
"""

    try:
        result = call_ollama(
            prompt=prompt,
            model=model,
            temperature=0,
            max_retries=2,
            json_mode=False,
            use_remote=use_remote
        )
        text = result if isinstance(result, str) else str(result)
        return {"issues": text[:500], "chapter_id": chapter_id, "status": "checked"}
    except Exception as e:
        logger.error(f"一致性检查失败: {e}")
        return {"issues": "一致性检查暂时不可用，请稍后重试", "chapter_id": chapter_id, "status": "error"}
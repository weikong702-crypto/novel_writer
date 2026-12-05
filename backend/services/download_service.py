import re
from models import Novel, Volume, Chapter
from services.short_service import get_short_chapter

# 对话行以这些符号开头时单独成段
_DIALOGUE_START = ('「', '『', '“', '‘', '"')
# 叙事句合并到约 90 字为一个自然段
_PARAGRAPH_TARGET = 90


def normalize_paragraphs(raw: str) -> list:
    """把「一句一行」的模型输出整理成自然段，供阅读与导出共用"""
    text = (raw or '').replace('\r\n', '\n').strip()
    if not text:
        return []

    paragraphs = []
    for block in re.split(r'\n\s*\n', text):
        lines = [line.strip() for line in block.split('\n') if line.strip()]
        buffer = ''

        def flush():
            nonlocal buffer
            if buffer:
                paragraphs.append(buffer)
                buffer = ''

        for line in lines:
            if line.startswith(_DIALOGUE_START):
                flush()
                paragraphs.append(line)
                continue
            buffer += line
            if len(buffer) >= _PARAGRAPH_TARGET:
                flush()
        flush()
    return paragraphs


def build_novel_text(novel_id: int, volume_id: int = None) -> str:
    """构建整本小说的纯文本内容"""
    novel = Novel.query.get(novel_id)
    if not novel:
        raise ValueError("小说不存在")

    lines = [novel.title or "未命名小说", ""]
    if (novel.writing_mode or 'long') == 'short':
        if volume_id:
            raise ValueError('短篇作品不支持按卷下载')
        chapter = get_short_chapter(novel_id)
        for para in normalize_paragraphs(chapter.content):
            lines.append(f"　　{para}")
            lines.append("")
        return "\n".join(lines)

    lines.insert(1, "=" * 40)
    lines.insert(2, "")

    # 查询卷
    query = Volume.query.filter_by(novel_id=novel_id).order_by(Volume.volume_number)
    if volume_id:
        query = query.filter(Volume.id == volume_id)
    volumes = query.all()
    if volume_id and not volumes:
        raise ValueError("卷不存在或不属于该小说")

    for vol in volumes:
        lines.append(vol.title or f"第{vol.volume_number}卷")
        lines.append("-" * 30)
        lines.append("")

        chapters = Chapter.query.filter_by(volume_id=vol.id)\
            .order_by(Chapter.chapter_number).all()
        for ch in chapters:
            if not ch.content:
                continue  # 跳过未生成的章节
            lines.append(ch.title or f"第{ch.chapter_number}章")
            lines.append("")
            # 统一整理为自然段，并加上中文书写习惯的段首缩进
            for para in normalize_paragraphs(ch.content):
                lines.append(f"　　{para}")
            lines.append("")
            lines.append("")  # 章节间空行

    return "\n".join(lines)


def _safe_filename(name: str, fallback: str) -> str:
    """去掉文件名里的非法字符，避免浏览器把它替换成随机名字"""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', '_', (name or '').strip())
    cleaned = cleaned.strip('._ ')
    return cleaned or fallback


def get_download_filename(novel_id: int, volume_id: int = None) -> str:
    """生成下载文件名：优先使用小说名（按卷下载时追加卷名）"""
    novel = Novel.query.get(novel_id)
    if not novel:
        raise ValueError("小说不存在")
    base = _safe_filename(novel.title, f"novel_{novel_id}")
    if (novel.writing_mode or 'long') == 'short' and volume_id:
        raise ValueError('短篇作品不支持按卷下载')
    if volume_id:
        vol = Volume.query.get(volume_id)
        if not vol:
            raise ValueError("卷不存在或不属于该小说")
        vol_label = _safe_filename(vol.title, f"第{vol.volume_number}卷")
        return f"{base}_{vol_label}.txt"
    return f"{base}.txt"
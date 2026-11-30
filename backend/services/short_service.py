"""短篇作品模式与唯一正文容器。"""
from models import Novel, Volume, Chapter

SHORT_MIN_WORDS = 3000
SHORT_MAX_WORDS = 20000
SHORT_DEFAULT_WORDS = 6000


def validate_target_words(value):
    message = '短篇目标字数必须为 3000-20000 的整数'
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        raise ValueError(message)
    try:
        words = int(value if value not in (None, '') else SHORT_DEFAULT_WORDS)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(message)
    if not SHORT_MIN_WORDS <= words <= SHORT_MAX_WORDS:
        raise ValueError(message)
    return words


def get_short_chapter(novel_id):
    novel = Novel.query.get(novel_id)
    if not novel:
        raise ValueError('小说不存在')
    if (novel.writing_mode or 'long') != 'short':
        raise ValueError('仅短篇作品具有短篇正文容器')
    chapters = (Chapter.query.join(Volume, Chapter.volume_id == Volume.id)
                .filter(Volume.novel_id == novel_id)
                .order_by(Chapter.id).all())
    if len(chapters) != 1:
        raise ValueError('短篇正文数据异常，请检查作品数据后重试')
    return chapters[0]

from datetime import datetime
from models import Chapter, ChapterVersion
from config import db

def save_version(chapter: Chapter, operation: str = 'modify') -> ChapterVersion:
    if not chapter.content and not chapter.outline:
        # 空章节无需生成历史版本
        return None
    latest = ChapterVersion.query.filter_by(chapter_id=chapter.id)\
        .order_by(ChapterVersion.version_number.desc()).first()
    version_number = (latest.version_number + 1) if latest else 1

    version = ChapterVersion(
        chapter_id=chapter.id,
        volume_id=chapter.volume_id,
        version_number=version_number,
        chapter_number=chapter.chapter_number,
        title=chapter.title,
        outline=chapter.outline,
        content=chapter.content,
        detailed_summary=chapter.detailed_summary,
        condensed_summary=chapter.condensed_summary,
        cliffhanger=chapter.cliffhanger,
        operation=operation
    )
    db.session.add(version)
    db.session.commit()
    return version


def restore_from_version(version_id: int) -> Chapter:
    version = ChapterVersion.query.get(version_id)
    if not version:
        raise ValueError("版本不存在")

    # 尝试查找现有章节
    chapter = Chapter.query.get(version.chapter_id) if version.chapter_id else None

    if not chapter:
        # 章节已被删除，重建
        from models import Volume
        vol = Volume.query.get(version.volume_id)
        if not vol:
            raise ValueError("所属卷已被删除，无法恢复")

        # 检查是否有同章节号的章节（可能已被其他章节占据）
        existing = Chapter.query.filter_by(volume_id=vol.id, chapter_number=version.chapter_number).first()
        if existing:
            # 如果同号章节已存在，则追加到最后
            max_num = db.session.query(db.func.max(Chapter.chapter_number))\
                .filter(Chapter.volume_id == vol.id).scalar() or 0
            new_number = max_num + 1
        else:
            new_number = version.chapter_number

        chapter = Chapter(
            volume_id=vol.id,
            chapter_number=new_number,
            title=version.title,
            outline=version.outline,
            content=version.content,
            detailed_summary=version.detailed_summary,
            condensed_summary=version.condensed_summary,
            cliffhanger=version.cliffhanger,
            status='completed'
        )
        db.session.add(chapter)
        db.session.commit()

        # 更新版本记录中的 chapter_id
        version.chapter_id = chapter.id
        db.session.commit()
    else:
        # 章节存在，直接还原
        chapter.title = version.title
        chapter.outline = version.outline
        chapter.content = version.content
        chapter.detailed_summary = version.detailed_summary
        chapter.condensed_summary = version.condensed_summary
        chapter.cliffhanger = version.cliffhanger
        chapter.status = 'completed'
        db.session.commit()

    return chapter
from models import Chapter, Foreshadowing, CharacterStateSnapshot, MajorEvent, ReadingProgress
from config import db
from agents.consistency_agent import analyze_change_impact
from utils.version_manager import save_version


def cleanup_chapter_dependents(chapter) -> None:
    """按依赖顺序清理章节的必填外键子表（不提交事务，由调用方统一 commit）"""
    chapter_id = chapter.id
    volume = chapter.volume
    novel_id = volume.novel_id if volume else None

    # 本章埋设的伏笔 chapter_id 不可为空，只能直接删除
    Foreshadowing.query.filter_by(chapter_id=chapter_id).delete(synchronize_session=False)
    # 本章回收的伏笔退回 pending，必须限定同一本小说，避免误伤其它小说同章号伏笔
    if novel_id is not None:
        Foreshadowing.query.filter_by(
            novel_id=novel_id, resolved_chapter_number=chapter.chapter_number
        ).update(
            {"status": "pending", "resolved_chapter_number": None, "resolved_at": None},
            synchronize_session=False
        )

    ReadingProgress.query.filter_by(chapter_id=chapter_id).delete(synchronize_session=False)
    CharacterStateSnapshot.query.filter_by(chapter_id=chapter_id).delete(synchronize_session=False)
    MajorEvent.query.filter_by(chapter_id=chapter_id).delete(synchronize_session=False)


def safe_delete_chapter(chapter_id: int, force: bool = False) -> dict:
    """
    安全删除章节：先分析影响，除非 force=True 否则拒绝高风险删除
    """
    report = analyze_change_impact(chapter_id, change_type="delete")

    if not report["can_safely_delete"] and not force:
        return {
            "deleted": False,
            "reason": "存在高风险依赖，需 force=true 强制删除",
            "report": report
        }

    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        raise ValueError("章节不存在")
    # 保存当前版本（标记为 delete）
    save_version(chapter, operation='delete')

    # 清理子表：本章埋的伏笔直接删除，本章回收的伏笔退回 pending，
    # 同时清理阅读进度、角色状态快照、重大事件，避免外键残留
    cleanup_chapter_dependents(chapter)

    db.session.delete(chapter)
    db.session.commit()

    return {
        "deleted": True,
        "report": report,
        "note": "已删除，相关伏笔状态已同步更新"
    }

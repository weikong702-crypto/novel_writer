from models import Chapter, Volume, Novel, Foreshadowing
from config import db

def analyze_change_impact(chapter_id: int, change_type: str = "modify") -> dict:
    """
    分析修改/删除某章的影响面
    change_type: modify / delete
    """
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        raise ValueError("章节不存在")

    volume = chapter.volume
    novel = volume.novel

    report = {
        "chapter": {
            "id": chapter.id,
            "number": chapter.chapter_number,
            "title": chapter.title,
            "status": chapter.status
        },
        "risks": [],
        "foreshadowings_planted": [],   # 本章埋的伏笔
        "foreshadowings_filled": [],    # 本章回收的伏笔
        "next_chapter_dependency": None,
        "can_safely_delete": True
    }

    # 1. 本章埋下的伏笔
    planted = Foreshadowing.query.filter_by(chapter_id=chapter_id).all()
    for fs in planted:
        report["foreshadowings_planted"].append({
            "id": fs.id,
            "content": fs.description,
            "importance": fs.importance,
            "status": fs.status
        })
        if fs.status == "pending":
            report["risks"].append(f"伏笔未回收：{fs.description}")
            if fs.importance == "critical":
                report["can_safely_delete"] = False

    # 2. 本章回收的伏笔（删除会导致前面的坑永远填不上）
    filled = Foreshadowing.query.filter_by(
        novel_id=novel.id, resolved_chapter_number=chapter.chapter_number
    ).all()
    for fs in filled:
        report["foreshadowings_filled"].append({
            "id": fs.id,
            "content": fs.description,
            "importance": fs.importance
        })
        if fs.importance == "critical":
            report["can_safely_delete"] = False
            report["risks"].append(f"本章回收了关键伏笔，删除会导致断线：{fs.description}")

    # 3. 下一章的衔接依赖
    next_ch = Chapter.query.filter(
        Chapter.volume_id == chapter.volume_id,
        Chapter.chapter_number == chapter.chapter_number + 1
    ).first()
    if next_ch and next_ch.content:
        report["next_chapter_dependency"] = {
            "id": next_ch.id,
            "number": next_ch.chapter_number,
            "opening_preview": next_ch.content[:200],
            "note": "删除或大幅修改本章后，下一章开头可能需要重写衔接"
        }
        if change_type == "delete":
            report["risks"].append("下一章已存在正文，删除本章会造成情节断层")

    # 4. 伏笔健康度（全书维度）
    all_fs = Foreshadowing.query.filter_by(novel_id=novel.id).all()
    total = len(all_fs)
    pending = [f for f in all_fs if f.status == "pending"]
    critical_pending = [f for f in pending if f.importance == "critical"]

    report["novel_health"] = {
        "total_foreshadowings": total,
        "pending": len(pending),
        "pending_rate": round(len(pending) / total * 100, 1) if total else 0,
        "critical_pending": len(critical_pending),
        "warning": None
    }
    if total > 0 and len(pending) / total > 0.25:
        report["novel_health"]["warning"] = f"未回收伏笔比例 {round(len(pending)/total*100,1)}% 超过25%，建议先回收部分伏笔"
    if critical_pending:
        report["novel_health"]["warning"] = f"存在 {len(critical_pending)} 个关键伏笔未回收，必须处理"

    return report
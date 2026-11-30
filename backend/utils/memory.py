from services.character_tracker import get_world_state_snapshot
from models import VolumeSummary, MajorEvent
from services.story_context import build_story_context

def build_context_memory(novel_id: int, volume_id: int, current_chapter_number: int) -> str:
    from models import Novel, Volume, Chapter

    novel = Novel.query.get(novel_id)
    volume = Volume.query.get(volume_id)
    if not novel or not volume:
        return ""

    parts = [build_story_context(novel)]

    # 2. 当前卷概要（优先使用卷群组摘要）
    vs = VolumeSummary.query.filter_by(volume_id=volume_id).first()
    if vs and vs.summary:
        parts.append(f"【当前卷概要】{vs.summary[:500]}")
    elif volume.summary:
        parts.append(f"【当前卷概要】{volume.summary[:500]}")

    # 3. 全局角色状态快照
    world_snapshot = get_world_state_snapshot(novel_id, up_to_chapter=current_chapter_number - 1)
    if world_snapshot:
        parts.append(world_snapshot)

    # 4. 重大事件年表（最近20个，按章节倒序）
    recent_events = MajorEvent.query.filter_by(novel_id=novel_id)\
        .filter(MajorEvent.chapter_number < current_chapter_number)\
        .order_by(MajorEvent.chapter_number.desc()).limit(20).all()
    if recent_events:
        event_lines = ["【重大事件年表（倒序）】"]
        for evt in reversed(recent_events):
            event_lines.append(f"第{evt.chapter_number}章 [{evt.event_type}] {evt.title}")
        parts.append("\n".join(event_lines))

    # 5. 最近5章详细摘要
    recent_chapters = Chapter.query.filter(
        Chapter.volume_id == volume_id,
        Chapter.chapter_number < current_chapter_number,
        Chapter.chapter_number >= current_chapter_number - 5,
        Chapter.detailed_summary.isnot(None),
        Chapter.detailed_summary != ''
    ).order_by(Chapter.chapter_number.desc()).all()

    if recent_chapters:
        parts.append("【近期章节回顾】")
        for ch in reversed(recent_chapters):
            parts.append(f"第{ch.chapter_number}章 {ch.title or ''}：{ch.detailed_summary[:300]}")

    # 6. 远章精简摘要（从已完成的卷摘要中取，不再逐章罗列）
    # 获取前面所有卷的卷摘要
    previous_volumes = Volume.query.filter(
        Volume.novel_id == novel_id,
        Volume.volume_number < volume.volume_number
    ).order_by(Volume.volume_number).all()

    if previous_volumes:
        vol_lines = ["【前卷概览】"]
        for pv in previous_volumes:
            pv_summary = VolumeSummary.query.filter_by(volume_id=pv.id).first()
            if pv_summary and pv_summary.summary:
                vol_lines.append(f"第{pv.volume_number}卷：{pv_summary.summary[:200]}")
        parts.append("\n".join(vol_lines))

    # 7. 上一章悬念
    prev_chapter = Chapter.query.filter_by(
        volume_id=volume_id,
        chapter_number=current_chapter_number - 1
    ).first()
    if not prev_chapter and current_chapter_number == 1:
        previous_volume = Volume.query.filter_by(
            novel_id=novel_id, volume_number=volume.volume_number - 1).first()
        if previous_volume:
            prev_chapter = Chapter.query.filter_by(volume_id=previous_volume.id)\
                .order_by(Chapter.chapter_number.desc()).first()
    if prev_chapter and prev_chapter.cliffhanger:
        parts.append(f"【上章悬念】{prev_chapter.cliffhanger}")
    if prev_chapter and prev_chapter.content:
        parts.append(f"【上一章正文结尾（必须自然承接）】\n{prev_chapter.content[-800:]}")

    # 8. 本卷完整章节路线：正文只能推进当前节点，不能提前消耗后续章节事件。
    route_chapters = Chapter.query.filter_by(volume_id=volume_id)\
        .order_by(Chapter.chapter_number).all()
    if route_chapters:
        route_lines = [
            f"【本卷完整章节路线（计划{volume.planned_chapters or len(route_chapters)}章）】"
        ]
        for ch in route_chapters:
            outline_lines = (ch.outline or '').splitlines()
            core = next((line.split('：', 1)[1] for line in outline_lines
                         if line.startswith('本章核心事件：')), outline_lines[0] if outline_lines else '')
            hook = next((line.split('：', 1)[1] for line in outline_lines
                         if line.startswith('本章结束时的具体悬念：')), '')
            marker = ' ← 当前章' if ch.chapter_number == current_chapter_number else ''
            route_lines.append(
                f"第{ch.chapter_number}章 {ch.title or ''}{marker}：{core[:160]}"
                + (f"；章末钩子：{hook[:80]}" if hook else '')
            )
        parts.append('\n'.join(route_lines))

    # 9. 待回收伏笔必须持续进入正文上下文，避免各章成为孤立内容。
    from models.novel import Foreshadowing
    pending = Foreshadowing.query.filter_by(novel_id=novel_id, status='pending')\
        .order_by(Foreshadowing.id.desc()).limit(12).all()
    if pending:
        parts.append('【待回收伏笔】\n' + '\n'.join(
            f"- 第{fs.buried_chapter_number}章埋设：{fs.description}"
            for fs in reversed(pending)
        ))

    return "\n\n".join(parts)
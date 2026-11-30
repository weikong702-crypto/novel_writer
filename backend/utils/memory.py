from services.character_tracker import get_world_state_snapshot
from models import VolumeSummary, MajorEvent
from services.story_context import build_story_context


def build_context_memory(novel_id: int, volume_id: int, current_chapter_number: int,
                         mode: str = 'full') -> str:
    """
    组装模型调用时的上下文记忆。

    mode:
      'full'  首段生成用：完整世界观 + 全量设定 + 所有摘要（可能较长）
      'lean'  续写/补写用：跳过世界观全文，只保留"之前发生了什么"（短，避免撑爆续写窗口）
    """
    from models import Novel, Volume, Chapter

    novel = Novel.query.get(novel_id)
    volume = Volume.query.get(volume_id)
    if not novel or not volume:
        return ""

    parts = []

    if mode == 'full':
        parts.append(build_story_context(novel))

    vs = VolumeSummary.query.filter_by(volume_id=volume_id).first()
    if vs and vs.summary:
        parts.append(f"【当前卷概要】{vs.summary[:500]}")
    elif volume.summary:
        parts.append(f"【当前卷概要】{volume.summary[:500]}")

    world_snapshot = get_world_state_snapshot(novel_id, up_to_chapter=current_chapter_number - 1)
    if world_snapshot:
        parts.append(world_snapshot)

    recent_events = MajorEvent.query.filter_by(novel_id=novel_id)\
        .filter(MajorEvent.chapter_number < current_chapter_number)\
        .order_by(MajorEvent.chapter_number.desc()).limit(20).all()
    if recent_events:
        event_lines = ["【重大事件年表（倒序）】"]
        for evt in reversed(recent_events):
            event_lines.append(f"第{evt.chapter_number}章 [{evt.event_type}] {evt.title}")
        parts.append("\n".join(event_lines))

    prev_volume_id = volume.id
    recent_chapters_query = Chapter.query.filter(
        Chapter.volume_id == prev_volume_id,
        Chapter.chapter_number < current_chapter_number,
        Chapter.chapter_number >= current_chapter_number - 5,
    ).order_by(Chapter.chapter_number.desc()).all()

    if recent_chapters_query:
        lines = ["【近期章节回顾（这些已经写过，不得重复情节）】"]
        for ch in reversed(recent_chapters_query):
            summary_text = None
            if ch.detailed_summary and ch.detailed_summary.strip():
                summary_text = ch.detailed_summary[:300]
            elif ch.content and ch.content.strip():
                first_para = ch.content.strip().split('\n\n')[0][:200]
                summary_text = f"（未生成摘要，正文开头：{first_para}…）"
            if summary_text:
                lines.append(f"第{ch.chapter_number}章 {ch.title or ''}：{summary_text}")
        if len(lines) > 1:
            parts.append("\n".join(lines))

    if mode == 'full':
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
    if mode == 'full' and prev_chapter and prev_chapter.content:
        # 只在首段给上一章结尾用于承接；续写段不再重复喂，避免模型回放上一章场景。
        parts.append(f"【上一章正文结尾（只承接动作，严禁重写该场景）】\n{prev_chapter.content[-500:]}")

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

    if mode == 'full':
        from models.novel import Foreshadowing
        pending = Foreshadowing.query.filter_by(novel_id=novel_id, status='pending')\
            .order_by(Foreshadowing.id.desc()).limit(12).all()
        if pending:
            parts.append('【待回收伏笔】\n' + '\n'.join(
                f"- 第{fs.buried_chapter_number}章埋设：{fs.description}"
                for fs in reversed(pending)
            ))

    return "\n\n".join(parts)
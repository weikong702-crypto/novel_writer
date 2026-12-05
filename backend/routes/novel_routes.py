from agents import generate_outline
from agents.outline_agent import polish_novel_section

import io
import json
import re
from sqlalchemy import func, or_
from services.ai_service import AIServiceError
from services.genre_service import (
    list_genres, novel_genre_payload, validate_selection, normalize_genre,
)
from services.trend_service import get_genre_trends
from services.inspiration_service import build_inspirations
from services.cast_service import (
    novel_cast_payload, normalize_protagonist, normalize_key_characters,
    sync_cast_to_characters, rename_protagonist_in_planning,
)
from flask import request, send_file
from loguru import logger
from utils import error, success
from services.short_service import validate_target_words, get_short_chapter
from services.scale_service import normalize_long_target_words
from . import novel_bp
from services.download_service import build_novel_text, get_download_filename
from models.novel import (
    Novel, Volume, Chapter, Foreshadowing, MajorEvent, ReadingProgress,
    GenerationTask, VolumeSummary, ChapterVersion, Character,
    CharacterRelationship, CharacterStateSnapshot, Item, MemoryItem, ChapterMemoryRef,
)
from config import db


@novel_bp.route('/<int:novel_id>/generate-outline', methods=['POST'])
def generate_novel_outline(novel_id):
    """为指定小说生成总纲"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    if not model:
        return error('必须指定模型名称')

    try:
        outline = generate_outline(novel_id, model, use_remote=use_remote)
        message = ('短篇大纲生成成功' if outline.get('writing_mode') == 'short'
                   else '总纲生成成功')
        return success(outline, message)
    except ValueError as e:
        return error(str(e))
    except AIServiceError:
        db.session.rollback()
        logger.exception('生成总纲失败')
        return error('大纲生成失败，请检查模型服务后重试；已保存内容不受影响')


@novel_bp.route('/<int:novel_id>/polish', methods=['POST'])
def polish_novel_content(novel_id):
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    if not model:
        return error('必须指定模型名称')
    try:
        text = polish_novel_section(
            novel_id,
            target=data.get('target', ''),
            content=data.get('content', ''),
            instruction=data.get('instruction', ''),
            model=model,
            use_remote=data.get('use_remote', False),
        )
        return success({'content': text}, '调整完成，请确认后保存')
    except ValueError as e:
        return error(str(e))
    except AIServiceError:
        db.session.rollback()
        return error('AI 调整失败，请检查模型服务后重试；原内容未被覆盖')


@novel_bp.route('/<int:novel_id>/download', methods=['GET'])
def download_novel(novel_id):
    """下载小说（TXT格式）"""
    volume_id = request.args.get('volume_id', type=int)
    try:
        text_content = build_novel_text(novel_id, volume_id)
    except ValueError as e:
        return error(str(e))

    filename = get_download_filename(novel_id, volume_id)
    data = io.BytesIO(text_content.encode('utf-8'))
    return send_file(
        data,
        mimetype='text/plain; charset=utf-8',
        as_attachment=True,
        download_name=filename
    )


@novel_bp.route('/meta/genres', methods=['GET'])
def genre_options():
    """题材库：供前端选择主题材/次题材"""
    return success(list_genres())


@novel_bp.route('/meta/genres/trends', methods=['GET'])
def genre_trends():
    """榜单热门题材：抓取公开榜单聚合，后端缓存 6 小时，refresh=1 强制刷新"""
    refresh = request.args.get('refresh') in ('1', 'true', 'yes')
    try:
        return success(get_genre_trends(force_refresh=refresh))
    except Exception:
        logger.exception('读取榜单题材失败')
        return error('榜单题材暂时不可用，请稍后重试')


@novel_bp.route('/meta/inspirations', methods=['GET'])
def inspiration_cards():
    """灵感卡片：按题材生成可开书的创意方向，同题材同 seed 输出一致"""
    genre = (request.args.get('genre') or 'xuanhuan').strip()
    seed = request.args.get('seed', default=0, type=int) or 0
    count = request.args.get('count', default=3, type=int) or 3
    try:
        return success(build_inspirations(genre, seed=seed, count=count))
    except ValueError as e:
        return error(str(e))


@novel_bp.route('', methods=['POST'])
def create_novel():
    data = request.get_json(silent=True) or {}
    title = (data.get('title') or '').strip()
    if not title:
        return error('标题不能为空')
    genre = normalize_genre(data.get('genre'))
    sub_genres = data.get('sub_genres') or []
    custom_tags = data.get('custom_tags') or []
    if not isinstance(sub_genres, list) or not isinstance(custom_tags, list):
        return error('题材参数格式错误')
    ok, msg = validate_selection(genre, sub_genres)
    if not ok:
        return error(msg)
    writing_mode = data.get('writing_mode', 'long') or 'long'
    if writing_mode not in ('long', 'short'):
        return error('作品模式仅支持长篇或短篇')
    try:
        if writing_mode == 'short':
            target_words = validate_target_words(data.get('target_words'))
        else:
            # 长篇用 target_words 表示全书目标字数，缺省按约 100 万，驱动分卷规模
            target_words = normalize_long_target_words(data.get('target_words'))
    except ValueError as e:
        return error(str(e))
    novel = Novel(title=title, writing_mode=writing_mode, target_words=target_words)
    novel.genre = genre
    novel.sub_genres = json.dumps([str(x).strip() for x in sub_genres if str(x).strip()], ensure_ascii=False)
    novel.custom_tags = json.dumps([str(x).strip() for x in custom_tags if str(x).strip()], ensure_ascii=False)
    novel.global_summary = data.get('outline', '') or ''
    novel.setting = data.get('setting', '') or ''
    novel.protagonist_setting = json.dumps(
        normalize_protagonist(data.get('protagonist')), ensure_ascii=False)
    novel.key_characters = json.dumps(
        normalize_key_characters(data.get('key_characters')), ensure_ascii=False)
    content_chapter_id = None
    try:
        db.session.add(novel)
        db.session.flush()
        sync_cast_to_characters(novel)
        if writing_mode == 'short':
            volume = Volume(novel_id=novel.id, volume_number=1, title='短篇正文', status='confirmed')
            db.session.add(volume)
            db.session.flush()
            chapter = Chapter(volume_id=volume.id, chapter_number=1, title=title, status='draft')
            db.session.add(chapter)
            db.session.flush()
            content_chapter_id = chapter.id
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception('创建小说失败')
        return error('创建失败，请稍后重试')
    return success({
        'id': novel.id, 'title': novel.title,
        'writing_mode': writing_mode, 'target_words': target_words,
        'content_chapter_id': content_chapter_id,
    }, '创建成功')


@novel_bp.route('/<int:novel_id>', methods=['GET'])
def get_novel(novel_id):
    novel = Novel.query.get(novel_id)
    if not novel:
        return error('小说不存在')
    content_chapter_id = None
    if (novel.writing_mode or 'long') == 'short':
        try:
            content_chapter_id = get_short_chapter(novel.id).id
        except ValueError as e:
            return error(str(e))
    return success({
        'id': novel.id,
        'title': novel.title,
        'outline': novel.outline or '',
        'setting': novel.setting or '',
        'writing_mode': novel.writing_mode or 'long',
        'target_words': novel.target_words,
        'content_chapter_id': content_chapter_id,
        **novel_genre_payload(novel),
        **novel_cast_payload(novel),
        'summary': _card_summary(novel, 220),
        'created_at': novel.created_at.strftime('%Y-%m-%d %H:%M:%S'),
        'updated_at': novel.updated_at.strftime('%Y-%m-%d %H:%M:%S') if novel.updated_at else '',
    })


def _card_summary(novel, limit=110):
    """生成适合列表卡片展示的简介：去掉 Markdown 标记并压缩空白"""
    raw = (novel.setting or novel.outline or '').strip()
    for marker in ('【小说标题】', '【世界观设定】', '【主线总纲】'):
        raw = raw.replace(marker, ' ')
    text = re.sub(r'[#*>`~\-]{1,}', ' ', raw)
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:limit]


@novel_bp.route('', methods=['GET'])
def list_novels():
    keyword = (request.args.get('keyword') or '').strip()
    query = Novel.query
    if keyword:
        like = f'%{keyword}%'
        query = query.filter(or_(
            Novel.title.like(like),
            Novel.setting.like(like),
            Novel.outline.like(like),
        ))
    novels = query.order_by(Novel.created_at.desc()).all()

    novel_ids = [n.id for n in novels]
    volume_counts = {}
    chapter_counts = {}
    if novel_ids:
        volume_counts = dict(
            db.session.query(Volume.novel_id, func.count(Volume.id))
            .filter(Volume.novel_id.in_(novel_ids))
            .group_by(Volume.novel_id).all()
        )
        chapter_counts = dict(
            db.session.query(Volume.novel_id, func.count(Chapter.id))
            .join(Chapter, Chapter.volume_id == Volume.id)
            .filter(Volume.novel_id.in_(novel_ids))
            .group_by(Volume.novel_id).all()
        )

    return success([{
        'id': n.id,
        'title': n.title,
        **novel_genre_payload(n),
        'summary': _card_summary(n),
        'writing_mode': n.writing_mode or 'long',
        'target_words': n.target_words,
        'volume_count': 0 if (n.writing_mode or 'long') == 'short' else volume_counts.get(n.id, 0),
        'chapter_count': 0 if (n.writing_mode or 'long') == 'short' else chapter_counts.get(n.id, 0),
        'created_at': n.created_at.strftime('%Y-%m-%d %H:%M:%S') if n.created_at else '',
        'updated_at': n.updated_at.strftime('%Y-%m-%d %H:%M:%S') if n.updated_at else '',
    } for n in novels])


@novel_bp.route('/<int:novel_id>', methods=['PUT'])
def update_novel(novel_id):
    novel = Novel.query.get(novel_id)
    if not novel:
        return error('小说不存在')
    data = request.get_json(silent=True) or {}
    previous_target_words = novel.target_words
    if 'writing_mode' in data and data.get('writing_mode') != (novel.writing_mode or 'long'):
        return error('作品模式创建后不可切换')
    if 'target_words' in data:
        try:
            if (novel.writing_mode or 'long') == 'short':
                novel.target_words = validate_target_words(data.get('target_words'))
            else:
                # 长篇：target_words 表示全书目标字数，用于推导分卷/总章规模
                novel.target_words = normalize_long_target_words(data.get('target_words'))
        except ValueError as e:
            return error(str(e))
    previous_protagonist = normalize_protagonist(novel.protagonist_setting)
    if 'title' in data:
        title = (data.get('title') or '').strip()
        if not title:
            return error('标题不能为空')
        novel.title = title
    if 'outline' in data:
        novel.outline = data.get('outline') or ''
    if 'setting' in data:
        novel.setting = data.get('setting') or ''
    if 'genre' in data or 'sub_genres' in data or 'custom_tags' in data:
        genre = normalize_genre(data.get('genre', novel.genre))
        sub_genres = data.get('sub_genres', json.loads(novel.sub_genres or '[]'))
        custom_tags = data.get('custom_tags', json.loads(novel.custom_tags or '[]'))
        if not isinstance(sub_genres, list) or not isinstance(custom_tags, list):
            return error('题材参数格式错误')
        ok, msg = validate_selection(genre, sub_genres)
        if not ok:
            return error(msg)
        novel.genre = genre
        novel.sub_genres = json.dumps([str(x).strip() for x in sub_genres if str(x).strip()], ensure_ascii=False)
        novel.custom_tags = json.dumps([str(x).strip() for x in custom_tags if str(x).strip()], ensure_ascii=False)
    if 'protagonist' in data:
        novel.protagonist_setting = json.dumps(
            normalize_protagonist(data.get('protagonist')), ensure_ascii=False)
    if 'key_characters' in data:
        novel.key_characters = json.dumps(
            normalize_key_characters(data.get('key_characters')), ensure_ascii=False)
    if 'protagonist' in data or 'key_characters' in data:
        sync_cast_to_characters(novel, previous_protagonist=previous_protagonist)
        rename_protagonist_in_planning(novel, previous_protagonist=previous_protagonist)
    db.session.commit()
    if novel.target_words != previous_target_words:
        if (novel.writing_mode or 'long') == 'short':
            return success(None, '目标字数已保存；重新生成大纲或正文后按新篇幅执行，已有内容不会被自动覆盖')
        return success(None, '全书目标字数已保存；重新生成总纲或分卷后按新规模执行，已有内容不会被自动覆盖')
    return success(None, '更新成功，人物设定已同步到角色卡')


@novel_bp.route('/<int:novel_id>', methods=['DELETE'])
def delete_novel(novel_id):
    novel = Novel.query.get(novel_id)
    if not novel:
        return error('小说不存在')

    volumes = Volume.query.filter_by(novel_id=novel_id).all()
    volume_ids = [v.id for v in volumes]
    chapter_ids = [
        c.id for c in Chapter.query.filter(Chapter.volume_id.in_(volume_ids)).all()
    ] if volume_ids else []

    # 先清理没有配置 ORM 级联的子表，避免外键残留
    if chapter_ids:
        ChapterVersion.query.filter(ChapterVersion.chapter_id.in_(chapter_ids)).delete(
            synchronize_session=False)
        Foreshadowing.query.filter(Foreshadowing.chapter_id.in_(chapter_ids)).delete(
            synchronize_session=False)
        MajorEvent.query.filter(MajorEvent.chapter_id.in_(chapter_ids)).delete(
            synchronize_session=False)
        CharacterStateSnapshot.query.filter(
            CharacterStateSnapshot.chapter_id.in_(chapter_ids)).delete(synchronize_session=False)
        ChapterMemoryRef.query.filter(ChapterMemoryRef.chapter_id.in_(chapter_ids)).delete(
            synchronize_session=False)
    if volume_ids:
        VolumeSummary.query.filter(VolumeSummary.volume_id.in_(volume_ids)).delete(
            synchronize_session=False)

    Foreshadowing.query.filter_by(novel_id=novel_id).delete(synchronize_session=False)
    MajorEvent.query.filter_by(novel_id=novel_id).delete(synchronize_session=False)
    ReadingProgress.query.filter_by(novel_id=novel_id).delete(synchronize_session=False)
    GenerationTask.query.filter_by(novel_id=novel_id).delete(synchronize_session=False)
    MemoryItem.query.filter_by(novel_id=novel_id).delete(synchronize_session=False)
    Item.query.filter_by(novel_id=novel_id).delete(synchronize_session=False)
    # 批量删除绕过 ORM 级联，角色关系与角色状态快照必须先行清理
    character_ids = [c.id for c in Character.query.filter_by(novel_id=novel_id).all()]
    if character_ids:
        CharacterRelationship.query.filter_by(novel_id=novel_id).delete(synchronize_session=False)
        CharacterStateSnapshot.query.filter(
            CharacterStateSnapshot.character_id.in_(character_ids)).delete(synchronize_session=False)
    Character.query.filter_by(novel_id=novel_id).delete(synchronize_session=False)

    for volume in volumes:
        db.session.delete(volume)
    db.session.delete(novel)
    db.session.commit()
    return success(None, '删除成功')


@novel_bp.route('/<int:novel_id>/outline', methods=['GET'])
def get_novel_outline(novel_id):
    novel = Novel.query.get(novel_id)
    if not novel:
        return error('小说不存在')
    return success({'outline': novel.outline or ''})


@novel_bp.route('/<int:novel_id>/outline', methods=['PUT'])
def save_novel_outline(novel_id):
    novel = Novel.query.get(novel_id)
    if not novel:
        return error('小说不存在')
    data = request.get_json(silent=True) or {}
    novel.outline = data.get('outline', '') or ''
    db.session.commit()
    message = '短篇大纲已保存' if (novel.writing_mode or 'long') == 'short' else '总纲已保存'
    return success(None, message)
import json
from flask import request
from sqlalchemy import or_
from utils.response import success, error
from models.novel import (
    Novel, Character, CharacterRelationship, CharacterStateSnapshot, Chapter, Volume, Item,
)
from services.character_tracker import (
    extract_and_update_characters,
    get_world_state_snapshot,
    check_character_consistency,
    ENTITY_TYPES,
    GENDERS,
    ENTITY_TYPE_LABELS,
    GENDER_LABELS,
    clean_item_name,
)
from . import character_bp
from config import db
from services.ai_service import AIServiceError

STATUS_LABEL = {'alive': '存活', 'dead': '已死亡'}
ITEM_TYPES = {'weapon', 'artifact', 'pill', 'system', 'other'}
ITEM_TYPE_LABELS = {'weapon': '武器', 'artifact': '法宝', 'pill': '丹药', 'system': '系统', 'other': '其他'}
FIELD_LABELS = {
    'description': '状态', 'detail': '状态', 'state': '状态', 'summary': '状态',
    'notes': '备注', 'note': '备注', 'remark': '备注',
    'location': '位置', 'position': '位置', 'place': '位置',
    'items': '物品', 'item': '物品', 'inventory': '物品',
    'mood': '情绪', 'emotion': '情绪',
    'injury': '伤势', 'injuries': '伤势', 'wound': '伤势',
    'power': '修为', 'realm': '修为', 'cultivation': '修为', 'level': '修为',
    'goal': '目标', 'attitude': '态度',
    'relationships': '关系', 'relationships_change': '关系', 'relationship': '关系',
    'action': '行动', 'ability': '能力', 'abilities': '能力',
}


def _value_text(value):
    """把嵌套的结构压成中文可读文本，避免出现 JSON 括号和英文键名"""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return '、'.join(_value_text(item) for item in value if item not in (None, ''))
    if isinstance(value, dict):
        return '；'.join(
            f'{FIELD_LABELS.get(key, key)}：{_value_text(val)}'
            for key, val in value.items() if val not in (None, '')
        )
    return str(value)


def _status_text(raw):
    """角色状态字段可能被 AI 提取成 JSON 字符串，这里转成可读中文文本"""
    text = (raw or '').strip()
    if not text or text[0] not in '{[':
        return text
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return text
    if isinstance(data, dict):
        parts = []
        for key, value in data.items():
            if key in ('status', '状态'):
                continue
            if value in (None, ''):
                continue
            parts.append(f'{FIELD_LABELS.get(key, key)}：{_value_text(value)}')
        if parts:
            return '；'.join(parts)
        return STATUS_LABEL.get(str(data.get('status')), str(data.get('status') or ''))
    if isinstance(data, list):
        return _value_text(data)
    return text


def _character_dict(character):
    data = character.to_dict()
    # AI 提取字段偶尔会带 JSON 结构，统一转成可读中文
    for field in ('current_status', 'personality', 'background', 'abilities', 'appearance', 'notes'):
        data[field] = _status_text(data.get(field))
    data['entity_type'] = character.entity_type or 'human'
    data['entity_type_label'] = ENTITY_TYPE_LABELS.get(data['entity_type'], '人物')
    data['gender_label'] = GENDER_LABELS.get(character.gender or 'unknown', '未知')
    data['gender_notes'] = character.gender_notes or ''
    return data


@character_bp.route('/novels/<int:novel_id>/characters', methods=['GET'])
def list_characters(novel_id):
    """获取小说角色（分页，支持姓名/别名筛选）"""
    try:
        page = max(1, int(request.args.get('page', 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = int(request.args.get('per_page', 20))
    except (TypeError, ValueError):
        per_page = 20
    per_page = max(1, min(per_page, 100))

    keyword = (request.args.get('keyword') or '').strip()
    entity_type = (request.args.get('entity_type') or '').strip()
    query = Character.query.filter_by(novel_id=novel_id)
    if keyword:
        like = f'%{keyword}%'
        query = query.filter(or_(Character.name.like(like), Character.alias.like(like)))
    if entity_type in ENTITY_TYPES:
        query = query.filter_by(entity_type=entity_type)

    total = query.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    characters = query.order_by(Character.last_appearance_chapter.desc(), Character.id)\
        .offset((page - 1) * per_page).limit(per_page).all()

    return success({
        'items': [_character_dict(c) for c in characters],
        'total': total,
        'page': page,
        'per_page': per_page,
        'total_pages': total_pages
    })


@character_bp.route('/characters/<int:character_id>', methods=['DELETE'])
def delete_character(character_id):
    """删除角色及其状态快照、关系记录；名下物品解除归属"""
    c = Character.query.get(character_id)
    if not c:
        return error('角色不存在', 404)
    name = c.name

    CharacterStateSnapshot.query.filter_by(character_id=character_id)\
        .delete(synchronize_session=False)
    CharacterRelationship.query.filter(or_(
        CharacterRelationship.character_a_id == character_id,
        CharacterRelationship.character_b_id == character_id
    )).delete(synchronize_session=False)
    Item.query.filter_by(owner_id=character_id)\
        .update({Item.owner_id: None}, synchronize_session='fetch')

    db.session.delete(c)
    db.session.commit()
    return success({'id': character_id, 'name': name}, '删除成功')


@character_bp.route('/characters/<int:character_id>', methods=['GET'])
def get_character_detail(character_id):
    """获取角色详细信息"""
    c = Character.query.get(character_id)
    if not c:
        return error('角色不存在', 404)
    return success(_character_dict(c))


@character_bp.route('/characters/<int:character_id>', methods=['PUT'])
def update_character(character_id):
    """手动更新角色卡"""
    c = Character.query.get(character_id)
    if not c:
        return error('角色不存在', 404)
    data = request.get_json(silent=True) or {}
    if 'entity_type' in data:
        if data['entity_type'] not in ENTITY_TYPES:
            return error('非法的实体类型')
        c.entity_type = data['entity_type']
    if 'gender' in data:
        if data['gender'] not in GENDERS:
            return error('非法的性别取值')
        c.gender = data['gender']
    for field in ['name', 'alias', 'gender_notes', 'age', 'appearance', 'personality',
                  'background', 'abilities', 'current_status', 'importance', 'is_alive',
                  'first_appearance_chapter', 'last_appearance_chapter', 'notes']:
        if field in data:
            setattr(c, field, data[field])
    db.session.commit()
    return success(None, '更新成功')


@character_bp.route('/novels/<int:novel_id>/items', methods=['GET'])
def list_items(novel_id):
    """物品/器灵列表（可按有无灵智筛选）"""
    keyword = (request.args.get('keyword') or '').strip()
    has_spirit = request.args.get('has_spirit')
    query = Item.query.filter_by(novel_id=novel_id)
    if keyword:
        like = f'%{keyword}%'
        query = query.filter(or_(Item.name.like(like), Item.spirit_name.like(like)))
    if has_spirit in ('true', 'false'):
        query = query.filter_by(has_spirit=(has_spirit == 'true'))
    items = query.order_by(Item.id.desc()).limit(500).all()
    return success([{
        **item.to_dict(),
        'name': clean_item_name(item.name) or item.name,
        'item_type_label': ITEM_TYPE_LABELS.get(item.item_type or 'other', '其他'),
        'spirit_gender_label': GENDER_LABELS.get(item.spirit_gender or '', '') if item.spirit_gender else '',
    } for item in items])


@character_bp.route('/novels/<int:novel_id>/items', methods=['POST'])
def create_item(novel_id):
    """手动新增物品/器灵（器灵可单独设置性别，普通物品可无性别）"""
    if not Novel.query.get(novel_id):
        return error('小说不存在', 404)
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    if not name:
        return error('物品名称不能为空')
    item_type = data.get('item_type') or 'other'
    if item_type not in ITEM_TYPES:
        return error('非法的物品类型')
    spirit_gender = data.get('spirit_gender') or ''
    if spirit_gender and spirit_gender not in GENDERS:
        return error('非法的器灵性别取值')
    owner_id = data.get('owner_id')
    if owner_id:
        owner = Character.query.get(owner_id)
        if not owner or owner.novel_id != novel_id:
            return error('持有者不存在或不属于该小说')
    item = Item(
        novel_id=novel_id,
        name=name,
        description=data.get('description') or '',
        item_type=item_type,
        has_spirit=bool(data.get('has_spirit')),
        spirit_name=(data.get('spirit_name') or '').strip(),
        spirit_gender=spirit_gender,
        spirit_personality=data.get('spirit_personality') or '',
        spirit_notes=data.get('spirit_notes') or '',
        owner_id=owner_id or None,
        notes=data.get('notes') or '',
    )
    db.session.add(item)
    db.session.commit()
    return success(item.to_dict(), '创建成功')


@character_bp.route('/items/<int:item_id>', methods=['DELETE'])
def delete_item(item_id):
    item = Item.query.get(item_id)
    if not item:
        return error('物品不存在', 404)
    db.session.delete(item)
    db.session.commit()
    return success(None, '删除成功')


@character_bp.route('/items/<int:item_id>', methods=['PUT'])
def update_item(item_id):
    """手动更新物品/器灵信息（器灵允许有性别，普通物品可无性别）"""
    item = Item.query.get(item_id)
    if not item:
        return error('物品不存在', 404)
    data = request.get_json(silent=True) or {}
    if 'item_type' in data:
        if data['item_type'] not in ITEM_TYPES:
            return error('非法的物品类型')
        item.item_type = data['item_type']
    if 'has_spirit' in data:
        item.has_spirit = bool(data['has_spirit'])
    if 'spirit_gender' in data:
        value = data['spirit_gender'] or ''
        if value and value not in GENDERS:
            return error('非法的器灵性别取值')
        item.spirit_gender = value
    for field in ['name', 'description', 'spirit_name', 'spirit_personality',
                  'spirit_notes', 'notes', 'owner_id', 'is_lost']:
        if field in data:
            setattr(item, field, data[field])
    db.session.commit()
    return success(item.to_dict(), '更新成功')


@character_bp.route('/novels/<int:novel_id>/world-snapshot', methods=['GET'])
def world_snapshot(novel_id):
    """获取当前世界状态快照"""
    up_to = request.args.get('up_to_chapter', type=int)
    snapshot = get_world_state_snapshot(novel_id, up_to)
    return success({'snapshot': snapshot})


@character_bp.route('/novels/<int:novel_id>/characters/extract', methods=['POST'])
def manual_extract_characters(novel_id):
    """手动触发角色提取（针对某章节）"""
    data = request.get_json(silent=True) or {}
    chapter_id = data.get('chapter_id')
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    if not chapter_id or not model:
        return error('缺少 chapter_id 或 model')

    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在', 404)
    if chapter.volume.novel_id != novel_id:
        return error('章节不属于该小说')

    try:
        extract_and_update_characters(chapter_id, model, use_remote=use_remote)
        return success(None, '角色提取完成')
    except ValueError as e:
        return error(str(e))
    except AIServiceError:
        return error('角色与道具整理失败，请检查模型服务后重试')


@character_bp.route('/novels/<int:novel_id>/characters/check-consistency', methods=['POST'])
def check_character_consistency_route(novel_id):
    """检查角色一致性"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    if not model:
        return error('必须指定模型')
    issues = check_character_consistency(novel_id, model)
    return success(issues, '检查完成')
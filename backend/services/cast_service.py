"""主角与重要人物设定。

用户可以在写正文前先设计主角和关键配角，这些信息会转成提示词约束，
注入总纲/卷纲/章纲/正文生成，保证人物形象前后一致。
设定是可选的：全部留空时不产生任何提示词。
"""
import json

from config import db

# 字段定义：(key, 中文标签)
PROTAGONIST_FIELDS = [
    ('name', '姓名'),
    ('gender', '性别'),
    ('age', '年龄'),
    ('identity', '身份/职业'),
    ('appearance', '外貌'),
    ('personality', '性格'),
    ('abilities', '能力/金手指'),
    ('goal', '目标/动机'),
    ('background', '背景'),
    ('notes', '补充'),
]

KEY_CHARACTER_FIELDS = [
    ('name', '姓名'),
    ('role', '定位'),
    ('gender', '性别'),
    ('relation', '与主角关系'),
    ('personality', '性格'),
    ('notes', '补充'),
]


def _load_dict(raw):
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def _load_list(raw):
    if isinstance(raw, list):
        return raw
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except (TypeError, ValueError):
        return []


def normalize_protagonist(raw):
    data = _load_dict(raw)
    return {key: str(data.get(key, '') or '').strip() for key, _ in PROTAGONIST_FIELDS}


def normalize_key_characters(raw):
    result = []
    for item in _load_list(raw):
        if not isinstance(item, dict):
            continue
        row = {key: str(item.get(key, '') or '').strip() for key, _ in KEY_CHARACTER_FIELDS}
        if any(row.values()):
            result.append(row)
    return result


def novel_cast_payload(novel):
    """返回前端展示用的主角与重要人物结构"""
    if not novel:
        return {'protagonist': normalize_protagonist({}), 'key_characters': []}
    return {
        'protagonist': normalize_protagonist(getattr(novel, 'protagonist_setting', '{}')),
        'key_characters': normalize_key_characters(getattr(novel, 'key_characters', '[]')),
    }


def build_cast_rules(novel):
    """把主角与重要人物设定转成提示词约束；未填写返回空串"""
    if not novel:
        return ''
    protagonist = normalize_protagonist(getattr(novel, 'protagonist_setting', '{}'))
    key_characters = normalize_key_characters(getattr(novel, 'key_characters', '[]'))

    protagonist_parts = [
        f"{label}：{protagonist[key]}" for key, label in PROTAGONIST_FIELDS if protagonist.get(key)
    ]
    if not protagonist_parts and not key_characters:
        return ''

    lines = ['【人物设定（必须遵守，不得前后矛盾）】']
    if protagonist_parts:
        lines.append('- 主角：' + '；'.join(protagonist_parts))
        if protagonist.get('name'):
            lines.append(f"- 本书主角姓名固定为「{protagonist['name']}」，人工设定优先级最高；禁止用其他人物替换主角，禁止沿用旧测试人物或提示词示例人物。")
        lines.append('- 主角的外貌、性格、能力边界与目标动机必须与上述设定一致，禁止随意更改。')

    for index, char in enumerate(key_characters, 1):
        parts = [f"{label}：{char[key]}" for key, label in KEY_CHARACTER_FIELDS if char.get(key)]
        if parts:
            lines.append(f'- 重要人物{index}：' + '；'.join(parts))
    if key_characters:
        lines.append('- 重要人物的立场、关系与说话方式应稳定，不得为了剧情方便突然反转。')

    lines.append('- 如需新增人物，不得与已有主角/重要人物的身份、关系和能力设定冲突。')
    return '\n'.join(lines)


def sync_cast_to_characters(novel, previous_protagonist=None):
    """把人工人物设定同步到角色卡；只修改设定字段，保留剧情状态和出场记录。"""
    from models import Character

    protagonist = normalize_protagonist(novel.protagonist_setting)
    previous = normalize_protagonist(previous_protagonist)
    synced = []

    def find_or_create(name, previous_name=''):
        character = Character.query.filter_by(novel_id=novel.id, name=name).first()
        if not character and previous_name and previous_name != name:
            character = Character.query.filter_by(novel_id=novel.id, name=previous_name).first()
            if character:
                character.name = name
        if not character:
            character = Character(novel_id=novel.id, name=name, gender='unknown')
            db.session.add(character)
        return character

    if protagonist.get('name'):
        character = find_or_create(protagonist['name'], previous.get('name', ''))
        character.importance = 10
        character.gender = protagonist.get('gender') or character.gender or 'unknown'
        character.appearance = protagonist.get('appearance', '')
        character.personality = protagonist.get('personality', '')
        character.abilities = protagonist.get('abilities', '')
        character.background = '；'.join(filter(None, [
            f"身份：{protagonist['identity']}" if protagonist.get('identity') else '',
            protagonist.get('background', ''),
            f"目标：{protagonist['goal']}" if protagonist.get('goal') else '',
        ]))
        character.notes = protagonist.get('notes', '')
        age = protagonist.get('age', '')
        if age.isdigit():
            character.age = int(age)
        synced.append(character)

    entity_types = {
        '器灵': 'spirit', '妖兽': 'beast', '物品': 'item',
        '系统': 'system', '组织': 'organization',
    }
    for item in normalize_key_characters(novel.key_characters):
        name = item.get('name', '')
        if not name:
            continue
        character = find_or_create(name)
        character.importance = max(character.importance or 0, 8)
        character.gender = item.get('gender') or character.gender or 'unknown'
        character.personality = item.get('personality', '')
        for keyword, entity_type in entity_types.items():
            if keyword in item.get('role', ''):
                character.entity_type = entity_type
                break
        character.background = '；'.join(filter(None, [
            f"定位：{item['role']}" if item.get('role') else '',
            f"与主角关系：{item['relation']}" if item.get('relation') else '',
        ]))
        character.notes = item.get('notes', '')
        synced.append(character)

    db.session.flush()
    return synced


def rename_protagonist_in_planning(novel, previous_protagonist=None):
    """主角改名时同步世界观、总纲、卷纲和章纲；历史正文保持原样，由用户决定是否重写。"""
    previous_name = normalize_protagonist(previous_protagonist).get('name', '')
    current_name = normalize_protagonist(novel.protagonist_setting).get('name', '')
    if not previous_name or not current_name or previous_name == current_name:
        return

    def replace_value(value):
        if isinstance(value, str):
            return value.replace(previous_name, current_name)
        if isinstance(value, list):
            return [replace_value(item) for item in value]
        if isinstance(value, dict):
            return {key: replace_value(item) for key, item in value.items()}
        return value

    novel.setting = (novel.setting or '').replace(previous_name, current_name)
    novel.outline = (novel.outline or '').replace(previous_name, current_name)
    for volume in novel.volumes:
        volume.summary = (volume.summary or '').replace(previous_name, current_name)
        data = _load_dict(volume.outline_data)
        if data:
            volume.outline_data = json.dumps(replace_value(data), ensure_ascii=False)
        for chapter in volume.chapters:
            chapter.outline = (chapter.outline or '').replace(previous_name, current_name)

import json
import re
import time

from loguru import logger
from config import db
from models.novel import Character, CharacterRelationship, CharacterStateSnapshot, Chapter, Volume, Novel, Item
from services.ai_service import call_ollama, AIServiceError
from services.skill_service import get_section, record_feedback

# ---------- AI 提取 Schema ----------
CHARACTER_EXTRACT_SCHEMA = {
    "type": "object",
    "required": ["characters"],
    "properties": {
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name"],
                "properties": {
                    "name": {"type": "string"},
                    "entity_type": {
                        "type": "string",
                        "enum": ["human", "beast", "spirit", "item", "system", "organization", "other"]
                    },
                    "gender": {
                        "type": "string",
                        "enum": ["male", "female", "unknown", "none", "fluid", "custom"]
                    },
                    "gender_notes": {"type": "string"},
                    "state": {"type": ["object", "string"]},
                    "location": {"type": "string"},
                    "position": {"type": "string"},
                    "relationships_change": {"type": ["object", "array", "string"]},
                    "items": {"type": ["array", "string"]},
                    "notes": {"type": "string"},
                    "status": {"type": "string"},
                    "description": {"type": "string"}
                }
            }
        }
    }
}

EXTRACT_PROMPT = """
你是一位小说角色分析师。请阅读本章正文，提取所有出现的角色及其状态变化。

【章节标题】{title}
【正文】
{content}

【已知角色列表】（已有的角色卡，仅供参考）
{known_characters}

【要求】
1. 识别本章中所有出现（提及或出场）的角色。
2. 对于每个角色，记录其当前状态（修为/伤势/情绪）、位置、关系变化、获得/失去的物品。
3. 如果是新角色（不在已知列表中），也需提取，并尽量推断其基本信息（性别、身份等）。
4. 如果角色在本章死亡，请在 state 中标注 "status": "dead"。
5. 关系变化应包含：新建立的关系、关系恶化/改善、关系解除等。
6. 物品变化应包含：获得的新物品、失去的物品（在 notes 中注明失去）。
7. name 必须是角色/实体的专有名称（如"林峰""归墟剑"），禁止把"与林峰的关系""感情变化"这类描述性短语当作角色名。
8. 必须判断实体类型 entity_type：human（人物）/beast（妖兽）/spirit（器灵）/item（重要物品）/system（系统）/organization（组织）/other（其他）。
9. 性别 gender 只能是 male/female/unknown/none/fluid/custom：器物、无灵智系统填 none 或 unknown；器灵或有人格的存在可填 male/female；性别会变化填 fluid；无法归类填 custom，并在 gender_notes 写明具体表现。
10. 不要把无灵智的普通物品、功法、地名当作角色；只有具备人格/意识、或在本章有独立戏份的实体才提取。
11. 只输出 JSON。
"""


# ---------- 角色名合法性过滤 ----------
# AI 提取常把「与林峰的关系」「感情变化」这类描述当成角色名，这里统一拦掉
RELATION_PHRASE_PATTERN = re.compile(
    r'(与|和|跟).{0,12}的?(关系|感情|恩怨|互动|态度|羁绊)'
    r'|关系变化|感情线|态度变化|未知人物|其他角色'
)
INVALID_CHARACTER_NAMES = {
    'unknown', 'none', 'null', 'n/a', '未知', '未知人物', '其他人', '其他角色',
    '众人', '路人', '无', '旁白', '叙述者'
}
MAX_CHARACTER_NAME_LEN = 16

ENTITY_TYPES = {'human', 'beast', 'spirit', 'item', 'system', 'organization', 'other'}
GENDERS = {'male', 'female', 'unknown', 'none', 'fluid', 'custom'}
ENTITY_TYPE_LABELS = {
    'human': '人物', 'beast': '妖兽', 'spirit': '器灵', 'item': '物品',
    'system': '系统', 'organization': '组织', 'other': '其他',
}
GENDER_LABELS = {
    'male': '男', 'female': '女', 'unknown': '未知', 'none': '无性别',
    'fluid': '可变', 'custom': '自定义',
}
# 状态字段中文映射：避免把 AI 返回的英文键名直接展示给用户
STATE_KEY_LABELS = {
    'description': '状态', 'desc': '状态', 'state': '状态', 'detail': '状态',
    'details': '状态', 'condition': '状态', 'status': '状态',
    'location': '位置', 'mood': '情绪', 'emotion': '情绪', 'feeling': '情绪',
    'injury': '伤势', 'injuries': '伤势', 'wound': '伤势', 'health': '身体状态',
    'power': '修为', 'realm': '修为', 'cultivation': '修为', 'level': '等级',
    'goal': '目标', 'motivation': '动机', 'attitude': '态度', 'action': '行动',
    'items': '物品', 'relationship': '关系', 'relationships': '关系',
    'summary': '概况', 'appearance': '外貌', 'age': '年龄', 'notes': '备注', 'note': '备注',
}
# 物品名里的提取脏后缀，例如“归墟剑（获得，源自靴子）”
DIRTY_ITEM_SUFFIX = re.compile(
    r'[（(【\[][^）)】\]]*(获得|失去|丢弃|转让|源自|来自)[^）)】\]]*[）)】\]]'
)


def clean_item_name(name) -> str:
    """清理 AI 提取的物品名：去掉“（获得…）”等后缀与包裹符号"""
    text = str(name or '').strip().strip('“”"\'')
    text = DIRTY_ITEM_SUFFIX.sub('', text).strip()
    text = re.sub(r'^(获得|得到|拾取)[了]?', '', text).strip()
    return text.strip('：:，,。.、 ')


def _readable_value(value) -> str:
    """把 dict/list/JSON 字符串压成可直接展示的中文文本"""
    if value is None:
        return ''
    if isinstance(value, dict):
        parts = []
        for key, val in value.items():
            text = _readable_value(val)
            if text:
                parts.append(f"{STATE_KEY_LABELS.get(str(key), str(key))}：{text}")
        return '，'.join(parts)
    if isinstance(value, (list, tuple)):
        return '、'.join(filter(None, (_readable_value(v) for v in value)))
    text = str(value).strip()
    if text[:1] in ('{', '['):
        try:
            return _readable_value(json.loads(text))
        except (TypeError, ValueError):
            return text
    return text


def _valid_character_name(name: str) -> bool:
    """判断 AI 提取出的名字是否是一个真实角色名"""
    text = (name or '').strip()
    if not text or len(text) > MAX_CHARACTER_NAME_LEN:
        return False
    if text.lower() in INVALID_CHARACTER_NAMES:
        return False
    if any(ch in text for ch in '，。；！？!,;:：\n\r\t'):
        return False
    if RELATION_PHRASE_PATTERN.search(text):
        return False
    return True


def extract_and_update_characters(chapter_id: int, model: str, use_remote: bool = False):
    """从章节正文中提取角色状态并更新数据库"""
    chapter = Chapter.query.get(chapter_id)
    if not chapter or not chapter.content:
        raise ValueError("章节不存在或尚无正文")

    volume = chapter.volume
    novel = volume.novel

    # 获取已知角色列表（简要信息）
    known = Character.query.filter_by(novel_id=novel.id).all()
    known_list = "\n".join([
        f"- {c.name}【{ENTITY_TYPE_LABELS.get(c.entity_type or 'human', '人物')}/"
        f"{GENDER_LABELS.get(c.gender or 'unknown', '未知')}】"
        f"（{'、'.join(filter(None, [c.abilities]))}）"
        for c in known
    ]) if known else "暂无"

    prompt = get_section('character.extract').format(
        title=chapter.title or '',
        content=chapter.content[:8000],
        known_characters=known_list
    )

    try:
        started_at = time.time()
        result = call_ollama(
            prompt=prompt,
            schema=CHARACTER_EXTRACT_SCHEMA,
            model=model,
            temperature=0,
            use_remote=use_remote
        )
    except AIServiceError as e:
        logger.error(f"角色提取失败: {e}")
        raise
    duration_ms = int((time.time() - started_at) * 1000)

    characters_data = result.get("characters", [])

    for char_data in characters_data:
        name = char_data.get("name", "").strip()
        if not _valid_character_name(name):
            if name:
                logger.debug(f"跳过非法角色名: {name}")
            continue

        # 实体类型与性别（缺失时保持默认/原值）
        entity_type = (char_data.get("entity_type") or "").strip().lower()
        if entity_type not in ENTITY_TYPES:
            entity_type = ""
        gender = (char_data.get("gender") or "").strip().lower()
        if gender not in GENDERS:
            gender = ""
        gender_notes = (char_data.get("gender_notes") or "").strip()

        # 查找或创建角色
        character = Character.query.filter_by(novel_id=novel.id, name=name).first()
        if not character:
            character = Character(
                novel_id=novel.id,
                name=name,
                entity_type=entity_type or "human",
                gender=gender or "unknown",
                gender_notes=gender_notes,
                first_appearance_chapter=chapter.chapter_number,
                last_appearance_chapter=chapter.chapter_number
            )
            db.session.add(character)
            # 此处绝不能 rollback 后再 merge：正文已经提交，失败应由上层隔离，
            # 否则会把当前会话里的章节对象一并回滚，后续所有查询都会报 PendingRollbackError。
            db.session.flush()
            if not character.id:
                character = Character.query.filter_by(novel_id=novel.id, name=name).first()
            logger.debug(f"Character '{name}' id={character.id}")
        else:
            character.last_appearance_chapter = chapter.chapter_number
            if entity_type:
                character.entity_type = entity_type
            if gender:
                character.gender = gender
            if gender_notes:
                character.gender_notes = gender_notes

        # 处理状态（兼容 dict / string / 扁平 status 字段）
        state_obj = char_data.get("state", {})
        if isinstance(state_obj, str):
            state_obj = {"status": state_obj}
        if not isinstance(state_obj, dict):
            state_obj = {}
        if "status" not in state_obj:
            flat_status = char_data.get("status", "alive")
            state_obj["status"] = flat_status

        character.current_status = json.dumps(state_obj, ensure_ascii=False)
        if state_obj.get("status") == "dead":
            character.is_alive = False
        elif state_obj.get("status") == "alive":
            character.is_alive = True

        # 位置（兼容 location / position）
        loc = _readable_value(char_data.get("location") or char_data.get("position") or "")[:200]

        # 关系变化（兼容 dict / array / string）
        raw_rels = char_data.get("relationships_change", {})
        rels_dict = {}
        if isinstance(raw_rels, dict):
            rels_dict = raw_rels
        elif isinstance(raw_rels, list):
            for item in raw_rels:
                if isinstance(item, dict):
                    k = item.get("related_to") or item.get("target") or item.get("name", "")
                    v = item.get("description") or item.get("type") or str(item)
                    if k:
                        rels_dict[k] = v
                elif isinstance(item, str):
                    rels_dict[item] = ""
        elif isinstance(raw_rels, str):
            rels_dict["unknown"] = raw_rels

        # 物品（兼容 list / string / list[object]）
        raw_items = char_data.get("items", [])
        item_names = []
        if isinstance(raw_items, list):
            for it in raw_items:
                if isinstance(it, str):
                    item_names.append(it)
                elif isinstance(it, dict):
                    n = it.get("name") or it.get("item") or str(it)
                    item_names.append(n)
        elif isinstance(raw_items, str):
            item_names = [raw_items]

        if not character.id:
            raise RuntimeError(f"角色 '{name}' 没有 id，无法创建快照")

        # 创建状态快照
        snapshot = CharacterStateSnapshot(
            character_id=character.id,
            chapter_id=chapter.id,
            state=json.dumps(state_obj, ensure_ascii=False),
            location=loc,
            relationships_change=json.dumps(rels_dict, ensure_ascii=False),
            items=json.dumps(item_names, ensure_ascii=False),
            notes=char_data.get("notes", "")
        )
        db.session.add(snapshot)
        db.session.flush()

        # 处理关系变化
        for other_name, rel_desc in rels_dict.items():
            other_name = str(other_name).strip()
            if not _valid_character_name(other_name):
                logger.debug(f"跳过非法关系对象名: {other_name}")
                continue
            other_char = Character.query.filter_by(novel_id=novel.id, name=other_name).first()
            if not other_char:
                other_char = Character(
                    novel_id=novel.id,
                    name=other_name,
                    first_appearance_chapter=chapter.chapter_number,
                    last_appearance_chapter=chapter.chapter_number
                )
                db.session.add(other_char)
                db.session.flush()
                if not other_char.id:
                    other_char = Character.query.filter_by(novel_id=novel.id, name=other_name).first()

            # 旧库中关系类型列只有 50 字符；AI 返回整段描述时必须截断，
            # 详细说明放 TEXT 字段，避免 DataError 1406 污染整次正文请求。
            relationship_type = _readable_value(rel_desc).strip()[:50] or '未分类关系'
            relationship_description = _readable_value(rel_desc).strip()
            existing_rel = CharacterRelationship.query.filter(
                ((CharacterRelationship.character_a_id == character.id) &
                 (CharacterRelationship.character_b_id == other_char.id)) |
                ((CharacterRelationship.character_a_id == other_char.id) &
                 (CharacterRelationship.character_b_id == character.id)),
                CharacterRelationship.relationship_type == relationship_type
            ).first()

            if not existing_rel:
                a_id, b_id = min(character.id, other_char.id), max(character.id, other_char.id)
                new_rel = CharacterRelationship(
                    novel_id=novel.id,
                    character_a_id=a_id,
                    character_b_id=b_id,
                    relationship_type=relationship_type,
                    description=relationship_description,
                    started_at_chapter=chapter.chapter_number
                )
                db.session.add(new_rel)

        # 处理物品
        for item_name in item_names:
            item_name = clean_item_name(item_name)
            if not item_name or len(item_name) > 50:
                continue
            existing_item = Item.query.filter_by(
                novel_id=novel.id,
                name=item_name,
                owner_id=character.id,
                is_lost=False
            ).first()
            if not existing_item:
                new_item = Item(
                    novel_id=novel.id,
                    name=item_name,
                    owner_id=character.id,
                    acquired_at_chapter=chapter.chapter_number
                )
                db.session.add(new_item)

        # 处理 notes 中可能提到的失去物品（简单关键词匹配）
        notes = _readable_value(char_data.get("notes", ""))
        if "失去" in notes or "丢弃" in notes or "转让" in notes:
            # 尝试从 notes 中提取物品名（简单处理，可根据需要优化）
            for item_name in item_names:
                if item_name in notes:
                    item = Item.query.filter_by(
                        novel_id=novel.id,
                        name=item_name,
                        owner_id=character.id,
                        is_lost=False
                    ).first()
                    if item:
                        item.is_lost = True
                        item.lost_at_chapter = chapter.chapter_number

    try:
        db.session.commit()
        logger.info(f"章节{chapter.chapter_number}角色状态提取完成，共处理{len(characters_data)}个角色")
    except Exception as e:
        # 只回滚本次角色后处理，正文在此之前已独立提交。
        db.session.rollback()
        logger.error(f"角色状态提取 commit 失败: {e}")
        raise AIServiceError('角色与道具整理失败，请稍后重试')
    record_feedback(
        'generate',
        novel_id=novel.id,
        chapter_id=chapter.id,
        section_key='character.extract',
        input_text=(chapter.content or '')[:2000],
        output_text=json.dumps(result, ensure_ascii=False),
        word_count=len(chapter.content or ''),
        duration_ms=duration_ms,
    )


def get_world_state_snapshot(novel_id: int, up_to_chapter: int = None) -> str:
    """生成全局世界状态快照（用于记忆系统）"""
    novel = Novel.query.get(novel_id)
    if not novel:
        return ""

    # 活跃角色（排除已死亡），按最近出现排序，最多取20个
    characters = Character.query.filter_by(novel_id=novel_id, is_alive=True)\
        .order_by(Character.last_appearance_chapter.desc()).limit(20).all()
    from services.cast_service import normalize_protagonist, normalize_key_characters
    manual_names = {normalize_protagonist(novel.protagonist_setting).get('name', '')}
    manual_names.update(item.get('name', '') for item in normalize_key_characters(novel.key_characters))
    manual_names.discard('')

    lines = ["【当前世界状态快照】"]
    for c in characters:
        # 获取该角色最新的快照；0 表示当前卷尚未产生前章，不能误读已有卡片。
        query = CharacterStateSnapshot.query.filter_by(character_id=c.id)
        if up_to_chapter is not None:
            query = query.join(Chapter).filter(Chapter.chapter_number <= up_to_chapter)
        latest = query.order_by(CharacterStateSnapshot.id.desc()).first()
        # 人工角色始终保留；其他角色必须有实际状态记录，避免旧测试角色卡污染新正文。
        if c.name not in manual_names and not latest:
            continue

        state_info = ""
        if latest:
            try:
                state_data = json.loads(latest.state) if latest.state else {}
            except (TypeError, ValueError):
                state_data = {}
            if not isinstance(state_data, dict):
                state_data = {}
            location = latest.location or "未知"
            # 过滤掉 status 字段，只显示有意义的状态，并转成中文可读文本
            state_parts = []
            for key, val in state_data.items():
                if key == "status":
                    continue
                text = _readable_value(val).strip('。；;，,、 ')
                if text:
                    state_parts.append(f"{STATE_KEY_LABELS.get(str(key), str(key))}：{text}")
            state_info = f"位于{location}"
            if state_parts:
                state_info += f"，{'、'.join(state_parts)}"
        else:
            state_info = "尚无详细状态记录"

        # 获取角色当前持有的物品（未丢失的）
        items = Item.query.filter_by(owner_id=c.id, is_lost=False).all()
        display_items = []
        for it in items[:5]:
            name = clean_item_name(it.name)
            if not name:
                continue
            display_items.append(f"{name}（器灵）" if it.has_spirit else name)
        items_str = "、".join(display_items) if display_items else "无"
        type_label = ENTITY_TYPE_LABELS.get(c.entity_type or 'human', '人物')
        gender_label = GENDER_LABELS.get(c.gender or 'unknown', '未知')
        gender_extra = f"，{c.gender_notes}" if c.gender_notes else ''
        alias_part = f"（{c.alias}）" if c.alias else ''
        lines.append(
            f"- {c.name}{alias_part}[类型:{type_label} 性别:{gender_label}{gender_extra}]："
            f"{state_info} | 物品：{items_str}"
        )

    return "\n".join(lines) if len(lines) > 1 else ""


def check_character_consistency(novel_id: int, model: str) -> list:
    """检查所有角色的一致性（简单规则 + AI辅助）"""
    characters = Character.query.filter_by(novel_id=novel_id).all()
    issues = []

    for c in characters:
        snapshots = CharacterStateSnapshot.query.filter_by(character_id=c.id)\
            .join(Chapter).order_by(Chapter.chapter_number).all()

        if len(snapshots) < 2:
            continue

        # 简单规则：检查是否从 alive 变为 dead 又变回 alive
        alive_states = []
        for snap in snapshots:
            state_data = json.loads(snap.state)
            alive_states.append(state_data.get("status", "alive"))
        # 如果出现 dead 之后又出现 alive，则报错
        dead_index = None
        for i, s in enumerate(alive_states):
            if s == "dead":
                dead_index = i
            elif s == "alive" and dead_index is not None:
                issues.append({
                    "severity": "high",
                    "category": "角色",
                    "description": f"角色「{c.name}」在第{snapshots[dead_index].chapter.chapter_number}章已死亡，但在第{snapshots[i].chapter.chapter_number}章又复活",
                    "suggestion": "请检查是否误判，或补充复活原因"
                })
                break

        # 更多复杂规则可调用AI进行语义分析，暂略

    return issues
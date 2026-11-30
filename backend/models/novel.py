from config import db   
from datetime import datetime
from sqlalchemy.orm import synonym



class Novel(db.Model):  # 小说
    __tablename__ = 'novels'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    genre = db.Column(db.String(50), default='')              # 主题材 key
    sub_genres = db.Column(db.Text, default='[]')             # 次题材 JSON 数组
    custom_tags = db.Column(db.Text, default='[]')            # 自定义题材标签 JSON 数组
    global_summary = db.Column(db.Text, default='')
    setting = db.Column(db.Text, default='')
    writing_mode = db.Column(db.String(16), nullable=False, default='long', server_default='long')
    target_words = db.Column(db.Integer, nullable=True)            # 短篇目标字数，长篇为 NULL
    protagonist_setting = db.Column(db.Text, default='{}')       # 主角设定 JSON
    key_characters = db.Column(db.Text, default='[]')            # 重要人物 JSON 数组
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    # 对外统一使用 outline 字段名，实际持久化在 global_summary 列
    outline = synonym('global_summary')

    volumes = db.relationship('Volume', backref='novel', lazy='dynamic', cascade='all, delete-orphan')
    characters = db.relationship('Character', backref='novel', lazy='dynamic', cascade='all, delete-orphan')

    def to_dict(self):
        return {'id': self.id, 'title': self.title,
                'global_summary': self.global_summary, 'setting': self.setting,
                'writing_mode': self.writing_mode or 'long', 'target_words': self.target_words,
                'protagonist_setting': self.protagonist_setting or '{}',
                'key_characters': self.key_characters or '[]'}



class Volume(db.Model):  # 卷
    __tablename__ = 'volumes' 
    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, db.ForeignKey('novels.id'), nullable=False)
    volume_number = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(255), nullable=False)
    summary = db.Column(db.Text, default='')
    planned_chapters = db.Column(db.Integer, default=0)       # 本卷预计章数，由大事件规模决定
    outline_data = db.Column(db.Text, default='{}')            # 结构化卷纲：关键事件、对手、成长、卷末钩子
    status = db.Column(db.String(20), default='draft')         # draft / confirmed / chapters_ready
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    chapters = db.relationship('Chapter', backref='volume', lazy='dynamic', cascade='all, delete-orphan')
    group_summaries = db.relationship('GroupSummary', backref='volume', lazy='dynamic', cascade='all, delete-orphan')

    __table_args__ = (db.UniqueConstraint('novel_id', 'volume_number', name='uk_novel_volume'),)

    def to_dict(self):
        return {'id': self.id, 'novel_id': self.novel_id,
                'volume_number': self.volume_number, 'title': self.title,
                'summary': self.summary, 'status': self.status,
                'planned_chapters': self.planned_chapters or 0}


 # 章节
class Chapter(db.Model):
    __tablename__ = 'chapters'

    id = db.Column(db.Integer, primary_key=True)
    volume_id = db.Column(db.Integer, db.ForeignKey('volumes.id'), nullable=False)
    chapter_number = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(255), default='')
    outline = db.Column(db.Text, default='')
    content = db.Column(db.Text, default='')
    detailed_summary = db.Column(db.Text, default='')
    condensed_summary = db.Column(db.String(500), default='')
    medium_summary = db.Column(db.Text, default='')
    cliffhanger = db.Column(db.String(500), default='')
    is_important = db.Column(db.Boolean, default=False)
    manual_edit_flag = db.Column(db.Boolean, default=False)
    status = db.Column(db.String(20), default='draft')
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    memory_refs = db.relationship('ChapterMemoryRef', backref='chapter', lazy='dynamic', cascade='all, delete-orphan')

    __table_args__ = (
        db.UniqueConstraint('volume_id', 'chapter_number', name='uk_volume_chapter'),
        db.Index('idx_volume_status', 'volume_id', 'status'),
    )

    def to_dict(self):
        return {'id': self.id, 'volume_id': self.volume_id,
                'chapter_number': self.chapter_number, 'title': self.title,
                'outline': self.outline, 'content': self.content,
                'detailed_summary': self.detailed_summary,
                'condensed_summary': self.condensed_summary,
                'medium_summary': self.medium_summary,
                'is_important': self.is_important,
                'manual_edit_flag': self.manual_edit_flag,
                'status': self.status}


class Character(db.Model):  # 角色
    __tablename__ = 'characters'
    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, db.ForeignKey('novels.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    alias = db.Column(db.String(255), default='')
    entity_type = db.Column(db.String(20), default='human')   # human/beast/spirit/item/system/organization/other
    gender = db.Column(db.String(20), default='unknown')      # male/female/unknown/none/fluid/custom
    gender_notes = db.Column(db.Text, default='')             # 性别补充说明（可变/自定义/无性别原因）
    age = db.Column(db.Integer, default=0)
    appearance = db.Column(db.Text, default='')
    personality = db.Column(db.Text, default='')
    background = db.Column(db.Text, default='')
    abilities = db.Column(db.Text, default='')
    current_status = db.Column(db.Text, default='')
    importance = db.Column(db.Integer, default=5)
    is_alive = db.Column(db.Boolean, default=True)
    first_appearance_chapter = db.Column(db.Integer, default=0)
    last_appearance_chapter = db.Column(db.Integer, default=0)
    notes = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    relationships_as_a = db.relationship('CharacterRelationship',
        foreign_keys='CharacterRelationship.character_a_id',
        backref='character_a', lazy='dynamic', cascade='all, delete-orphan')
    relationships_as_b = db.relationship('CharacterRelationship',
        foreign_keys='CharacterRelationship.character_b_id',
        backref='character_b', lazy='dynamic', cascade='all, delete-orphan')
    # 级联必须配置在 one-to-many 一侧（Character.owned_items），
    # 不能放在 backref(Item.owner) 上，否则 SQLAlchemy 配置映射报错。
    owned_items = db.relationship('Item',
        foreign_keys='Item.owner_id',
        backref=db.backref('owner', lazy='joined'),
        lazy='dynamic', cascade='all, delete-orphan')

    __table_args__ = (db.UniqueConstraint('novel_id', 'name', name='uk_novel_character'),)

    def to_dict(self):
        return {'id': self.id, 'novel_id': self.novel_id, 'name': self.name,
                'alias': self.alias, 'entity_type': self.entity_type or 'human',
                'gender': self.gender, 'gender_notes': self.gender_notes or '',
                'age': self.age,
                'appearance': self.appearance, 'personality': self.personality,
                'background': self.background, 'abilities': self.abilities,
                'current_status': self.current_status, 'importance': self.importance,
                'is_alive': self.is_alive, 'notes': self.notes,
                'first_appearance_chapter': self.first_appearance_chapter,
                'last_appearance_chapter': self.last_appearance_chapter}
    
    @property
    def latest_snapshot(self):
        return CharacterStateSnapshot.query.filter_by(character_id=self.id)\
            .order_by(CharacterStateSnapshot.id.desc()).first()

class CharacterRelationship(db.Model):  # 角色关系
    __tablename__ = 'character_relationships'
    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, db.ForeignKey('novels.id'), nullable=False)
    character_a_id = db.Column(db.Integer, db.ForeignKey('characters.id'), nullable=False)
    character_b_id = db.Column(db.Integer, db.ForeignKey('characters.id'), nullable=False)
    relationship_type = db.Column(db.String(50), nullable=False)
    description = db.Column(db.Text, default='')
    started_at_chapter = db.Column(db.Integer, default=0)
    ended_at_chapter = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        db.UniqueConstraint('character_a_id', 'character_b_id', 'relationship_type',
                            name='uk_relationship_pair'),
    )

    def to_dict(self):
        return {'id': self.id, 'novel_id': self.novel_id,
                'character_a_id': self.character_a_id,
                'character_b_id': self.character_b_id,
                'relationship_type': self.relationship_type,
                'description': self.description,
                'started_at_chapter': self.started_at_chapter,
                'ended_at_chapter': self.ended_at_chapter}




class CharacterStateSnapshot(db.Model):
    """角色状态快照（每章结束后记录一次，用于回溯和一致性检查）"""
    __tablename__ = 'character_state_snapshots'

    id = db.Column(db.Integer, primary_key=True)
    character_id = db.Column(db.Integer, db.ForeignKey('characters.id'), nullable=False, index=True)
    chapter_id = db.Column(db.Integer, db.ForeignKey('chapters.id'), nullable=False, index=True)
    state = db.Column(db.Text, default='{}')              # JSON：当前状态详情（修为、伤势、情绪等）
    location = db.Column(db.String(200), default='')      # 当前位置
    relationships_change = db.Column(db.Text, default='{}') # JSON：关系变化
    items = db.Column(db.Text, default='[]')              # JSON：持有物品列表（物品名或ID）
    notes = db.Column(db.Text, default='')                # 备注
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    character = db.relationship('Character', backref=db.backref('state_snapshots', lazy='dynamic', cascade='all, delete-orphan', passive_deletes=True))
    chapter = db.relationship('Chapter', backref=db.backref('character_snapshots', lazy='dynamic', cascade='all, delete-orphan', passive_deletes=True))


class Item(db.Model):
    """物品/道具"""
    __tablename__ = 'items'

    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, db.ForeignKey('novels.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, default='')
    item_type = db.Column(db.String(20), default='other')    # weapon/artifact/pill/system/other
    has_spirit = db.Column(db.Boolean, default=False)        # 是否为器灵/有灵智
    spirit_name = db.Column(db.String(100), default='')      # 器灵名称
    spirit_gender = db.Column(db.String(20), default='')     # 器灵性别：male/female/unknown/none/fluid/custom
    spirit_personality = db.Column(db.Text, default='')      # 器灵性格
    spirit_notes = db.Column(db.Text, default='')            # 器灵补充说明
    owner_id = db.Column(db.Integer, db.ForeignKey('characters.id'), nullable=True)  # 当前持有者
    acquired_at_chapter = db.Column(db.Integer, default=0)   # 获得章节
    lost_at_chapter = db.Column(db.Integer, default=0)       # 丢失/转移章节
    is_lost = db.Column(db.Boolean, default=False)
    notes = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    novel = db.relationship('Novel', backref=db.backref('items', lazy='dynamic', cascade='all, delete-orphan', passive_deletes=True))
    # owner 已在 Character 中定义为 backref

    def to_dict(self):
        return {
            'id': self.id,
            'novel_id': self.novel_id,
            'name': self.name,
            'description': self.description or '',
            'item_type': self.item_type or 'other',
            'has_spirit': bool(self.has_spirit),
            'spirit_name': self.spirit_name or '',
            'spirit_gender': self.spirit_gender or '',
            'spirit_personality': self.spirit_personality or '',
            'spirit_notes': self.spirit_notes or '',
            'owner_id': self.owner_id,
            'owner_name': self.owner.name if self.owner else '',
            'acquired_at_chapter': self.acquired_at_chapter or 0,
            'is_lost': bool(self.is_lost),
            'notes': self.notes or '',
        }

class MemoryItem(db.Model): # 内存项
    __tablename__ = 'memory_items'
    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, db.ForeignKey('novels.id'), nullable=False)
    memory_type = db.Column(db.String(30), nullable=False)
    subject = db.Column(db.String(100), nullable=False)
    content = db.Column(db.Text, nullable=False)
    importance = db.Column(db.Integer, default=5)
    is_active = db.Column(db.Boolean, default=True)
    last_updated_chapter = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    novel = db.relationship('Novel', backref=db.backref('memory_items', lazy='dynamic'))

    chapter_refs = db.relationship('ChapterMemoryRef', backref='memory_item',
                                   lazy='dynamic', cascade='all, delete-orphan')

    __table_args__ = (db.Index('idx_novel_type', 'novel_id', 'memory_type'),)

    def to_dict(self):
        return {'id': self.id, 'novel_id': self.novel_id,
                'memory_type': self.memory_type, 'subject': self.subject,
                'content': self.content, 'importance': self.importance,
                'is_active': self.is_active,
                'last_updated_chapter': self.last_updated_chapter}



class ChapterMemoryRef(db.Model): # 章节内存引用
    __tablename__ = 'chapter_memory_refs'
    id = db.Column(db.Integer, primary_key=True)
    chapter_id = db.Column(db.Integer, db.ForeignKey('chapters.id'), nullable=False)
    memory_item_id = db.Column(db.Integer, db.ForeignKey('memory_items.id'), nullable=False)
    ref_type = db.Column(db.String(20), default='mentioned')
    created_at = db.Column(db.DateTime, default=datetime.now)

    __table_args__ = (
        db.UniqueConstraint('chapter_id', 'memory_item_id', 'ref_type',
                            name='uk_chapter_memory'),
    )


class GroupSummary(db.Model): # 章节组摘要
    __tablename__ = 'group_summaries'
    id = db.Column(db.Integer, primary_key=True)
    volume_id = db.Column(db.Integer, db.ForeignKey('volumes.id'), nullable=False)
    start_chapter = db.Column(db.Integer, nullable=False)
    end_chapter = db.Column(db.Integer, nullable=False)
    summary = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.now)

    __table_args__ = (db.UniqueConstraint('volume_id', 'start_chapter', name='uk_volume_group'),)

    def to_dict(self):
        return {'id': self.id, 'volume_id': self.volume_id,
                'start_chapter': self.start_chapter,
                'end_chapter': self.end_chapter, 'summary': self.summary}





class Foreshadowing(db.Model):
    __tablename__ = 'foreshadowings'

    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, db.ForeignKey('novels.id'), nullable=False)
    chapter_id = db.Column(db.Integer, db.ForeignKey('chapters.id'), nullable=False)
    buried_chapter_number = db.Column(db.Integer, nullable=False, default=0)  # 新增：埋设章节号（方便计算距离）
    description = db.Column(db.Text, nullable=False)
    importance = db.Column(db.String(20), default='normal')   # critical / normal / minor
    status = db.Column(db.String(20), default='pending')      # pending / filled / abandoned
    expected_resolve_chapter = db.Column(db.Integer, nullable=True)
    resolved_chapter_number = db.Column(db.Integer, nullable=True)  # 新增：回收时的章节号
    related_character_ids = db.Column(db.Text, default='[]')  # JSON 数组
    notes = db.Column(db.Text, default='')                    # 新增：备注
    created_at = db.Column(db.DateTime, default=datetime.now)
    resolved_at = db.Column(db.DateTime, nullable=True)

    novel = db.relationship('Novel', backref=db.backref('foreshadowings', lazy='dynamic'))
    chapter = db.relationship('Chapter', backref=db.backref('foreshadowings', lazy='dynamic'))


class ChapterVersion(db.Model):
    __tablename__ = 'chapter_versions'

    id = db.Column(db.Integer, primary_key=True)
    chapter_id = db.Column(db.Integer, db.ForeignKey('chapters.id'), nullable=True)  # 允许为空（章节删除后）
    volume_id = db.Column(db.Integer, db.ForeignKey('volumes.id'), nullable=False)   # 新增，用于恢复
    version_number = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(255), default='')
    outline = db.Column(db.Text, default='')
    content = db.Column(db.Text, default='')
    detailed_summary = db.Column(db.Text, default='')
    condensed_summary = db.Column(db.String(500), default='')
    cliffhanger = db.Column(db.String(500), default='')
    operation = db.Column(db.String(20), default='modify')
    chapter_number = db.Column(db.Integer, nullable=False)  # 保存章节号，便于重建
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    chapter = db.relationship('Chapter', backref=db.backref('versions', lazy='dynamic'))





class GenerationTask(db.Model):
    __tablename__ = 'generation_tasks'

    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, db.ForeignKey('novels.id'), nullable=False)
    volume_id = db.Column(db.Integer, db.ForeignKey('volumes.id'), nullable=True)  # 整卷生成时指定
    task_type = db.Column(db.String(20), default='volume')  # volume / chapter / batch
    status = db.Column(db.String(20), default='pending')    # pending / running / paused / completed / failed
    current_step = db.Column(db.String(30), default='')     # outline / chapter_outlines / content / summary
    progress = db.Column(db.Float, default=0.0)             # 0~100
    model = db.Column(db.String(100))
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    novel = db.relationship('Novel', backref=db.backref('generation_tasks', lazy='dynamic'))
    volume = db.relationship('Volume', backref=db.backref('generation_tasks', lazy='dynamic'))




class VolumeSummary(db.Model):
    """卷级群组摘要（一卷写完自动生成）"""
    __tablename__ = 'volume_summaries'

    id = db.Column(db.Integer, primary_key=True)
    volume_id = db.Column(db.Integer, db.ForeignKey('volumes.id'), nullable=False, unique=True)
    summary = db.Column(db.Text, default='')               # 500字左右压缩摘要
    key_events = db.Column(db.Text, default='[]')          # JSON：本卷关键事件列表
    character_arcs = db.Column(db.Text, default='{}')      # JSON：本卷主要角色成长弧
    generated_at = db.Column(db.DateTime, default=datetime.utcnow)

    volume = db.relationship('Volume', backref=db.backref('volume_summary', uselist=False))


class MajorEvent(db.Model):


    """重大事件（全局滚动记忆）"""
    __tablename__ = 'major_events'

    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, db.ForeignKey('novels.id'), nullable=False)
    chapter_id = db.Column(db.Integer, db.ForeignKey('chapters.id'), nullable=False)
    chapter_number = db.Column(db.Integer, nullable=False)
    event_type = db.Column(db.String(50), nullable=False)   # battle/breakthrough/death/alliance/betrayal/discovery/other
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default='')
    involved_characters = db.Column(db.Text, default='[]')  # JSON：参与角色ID列表
    significance = db.Column(db.Integer, default=5)         # 1-10 重要性评分
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    novel = db.relationship('Novel', backref=db.backref('major_events', lazy='dynamic', cascade='all, delete-orphan', passive_deletes=True))
    chapter = db.relationship('Chapter', backref=db.backref('major_events', lazy='dynamic', cascade='all, delete-orphan', passive_deletes=True))



class ReadingProgress(db.Model):
    __tablename__ = 'reading_progress'
    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, db.ForeignKey('novels.id'), nullable=False)
    chapter_id = db.Column(db.Integer, db.ForeignKey('chapters.id'), nullable=False)
    paragraph_position = db.Column(db.Integer, default=0)  # 滚动位置（段落索引）
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    novel = db.relationship('Novel', backref=db.backref('reading_progress', uselist=False))
    chapter = db.relationship('Chapter')



class RemoteAPIConfig(db.Model):
    __tablename__ = 'remote_api_configs'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)           # 配置名称（如 "DeepSeek Online"）
    api_base = db.Column(db.String(500), nullable=False)       # API 地址（如 https://api.deepseek.com/v1）
    api_key = db.Column(db.String(500), nullable=False)        # API Key
    model = db.Column(db.String(100), nullable=False)          # 模型名（如 deepseek-chat）
    provider = db.Column(db.String(50), default='openai')      # 提供商类型：openai / deepseek / custom
    is_active = db.Column(db.Boolean, default=False)           # 是否为当前激活的远程配置
    max_tokens = db.Column(db.Integer, default=4096)
    temperature = db.Column(db.Float, default=0.0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class SkillVersion(db.Model):
    """Skill 版本：写作规则/提示词的可版本化实体，与小说设定库完全分离"""
    __tablename__ = 'skill_versions'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default='')
    status = db.Column(db.String(20), nullable=False, default='draft')   # draft / active / archived
    is_default = db.Column(db.Boolean, default=False)
    parent_version_id = db.Column(db.Integer, nullable=True)             # 基于哪个版本复制而来
    sections = db.Column(db.Text, default='{}')                          # JSON: section_key -> content
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    activated_at = db.Column(db.DateTime, nullable=True)


class SkillFeedbackLog(db.Model):
    """Skill 反馈日志：每次 AI 生成与用户行为的原始信号，为自我升级提供数据底座"""
    __tablename__ = 'skill_feedback_logs'

    id = db.Column(db.Integer, primary_key=True)
    novel_id = db.Column(db.Integer, nullable=True, index=True)
    chapter_id = db.Column(db.Integer, nullable=True, index=True)
    skill_version_id = db.Column(db.Integer, nullable=True, index=True)
    section_key = db.Column(db.String(100), nullable=True)
    action = db.Column(db.String(30), nullable=False, index=True)        # generate/rewrite/rollback/adopt/delete/manual_edit
    input_excerpt = db.Column(db.Text, default='')
    output_excerpt = db.Column(db.Text, default='')
    word_count = db.Column(db.Integer, default=0)
    duration_ms = db.Column(db.Integer, default=0)
    self_check_warnings = db.Column(db.Text, default='[]')               # JSON
    feedback_label = db.Column(db.String(50), nullable=True)             # ooc/节奏差/伏笔遗忘/套路化/写得好
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

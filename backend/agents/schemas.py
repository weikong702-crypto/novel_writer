OUTLINE_SCHEMA = {
    "type": "object",
    "required": ["main_plot", "volumes", "character_growth", "key_nodes"],
    "properties": {
        "main_plot": {
            "type": "string",
            "minLength": 80,
            "description": "主线脉络"
        },
        "volumes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["volume_number", "title", "start_chapter", "end_chapter", "core_event", "main_enemy", "summary"],
                "properties": {
                    "volume_number": {"type": "integer"},
                    "title": {"type": "string", "minLength": 2},
                    "start_chapter": {"type": "integer"},
                    "end_chapter": {"type": "integer"},
                    "core_event": {"type": "string", "minLength": 3},
                    "main_enemy": {"type": "string"},
                    "summary": {"type": "string", "minLength": 20}
                }
            },
            "minItems": 3
        },
        "character_growth": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["stage", "description"],
                "properties": {
                    "stage": {"type": "integer"},
                    "description": {"type": "string", "minLength": 3}
                }
            },
            "minItems": 5
        },
        "key_nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["node_number", "description"],
                "properties": {
                    "node_number": {"type": "integer"},
                    "description": {"type": "string", "minLength": 2}
                }
            },
            "minItems": 15
        }
    }
}




VOLUME_OUTLINE_SCHEMA = {
    "type": "object",
    "required": [
        "volume_number",
        "title",
        "core_conflict",
        "main_enemy",
        "key_events",
        "start_chapter",
        "end_chapter",
        "protagonist_change",
        "cliffhanger"
    ],
    "properties": {
        "volume_number": {"type": "integer", "description": "卷号（从1开始递增）"},
        "title": {"type": "string", "description": "卷名"},
        "core_conflict": {"type": "string", "description": "本卷核心矛盾/冲突，100-200字"},
        "main_enemy": {"type": "string", "description": "本卷主要敌人/阻碍势力"},
        "key_events": {
            "type": "array",
            "items": {"type": "string"},
            "description": "本卷关键事件列表，至少5个，按时间顺序排列"
        },
        "start_chapter": {"type": "integer", "description": "起始章节号"},
        "end_chapter": {"type": "integer", "description": "结束章节号"},
        "protagonist_change": {"type": "string", "description": "主角在本卷的成长/变化"},
        "cliffhanger": {"type": "string", "description": "卷末悬念/钩子"}
    }
}





VOLUME_PLAN_SCHEMA = {
    "type": "object",
    "required": ["volumes"],
    "properties": {
        "volumes": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": [
                    "volume_number", "title", "core_event", "main_enemy",
                    "key_events", "planned_chapters", "protagonist_change", "cliffhanger"
                ],
                "properties": {
                    "volume_number": {"type": "integer"},
                    "title": {"type": "string"},
                    "core_event": {"type": "string", "description": "贯穿本卷、直到卷末才解决的大事件"},
                    "main_enemy": {"type": "string"},
                    "key_events": {"type": "array", "items": {"type": "string"}},
                    "planned_chapters": {"type": "integer", "minimum": 1},
                    "protagonist_change": {"type": "string"},
                    "cliffhanger": {"type": "string"},
                    "summary": {"type": "string"}
                }
            }
        }
    }
}


CHAPTER_OUTLINE_SCHEMA = {
    "type": "object",
    "required": [
        "chapter_number",
        "title",
        "core_event",
        "characters_involved",
        "key_dialogue_or_action",
        "emotional_tone",
        "cliffhanger",
        "estimated_words"
    ],
    "properties": {
        "chapter_number": {"type": "integer", "description": "章节号（从1开始递增）"},
        "title": {"type": "string", "description": "章节标题"},
        "core_event": {"type": "string", "description": "本章核心事件，50-150字"},
        "characters_involved": {
            "type": "array",
            "items": {"type": "string"},
            "description": "本章出场的主要角色名列表"
        },
        "key_dialogue_or_action": {"type": "string", "description": "关键对话或动作场面描述，30-80字"},
        "emotional_tone": {"type": "string", "description": "本章情感基调（如紧张、温馨、悲壮、幽默等）"},
        "cliffhanger": {"type": "string", "description": "章末悬念/钩子，吸引读者继续阅读"},
        "estimated_words": {"type": "integer", "description": "本章预计字数（2000-5000之间）"}
    }
}


CHAPTER_BATCH_OUTLINE_SCHEMA = {
    "type": "object",
    "required": ["chapters"],
    "properties": {
        "chapters": {
            "type": "array",
            "minItems": 1,
            "items": CHAPTER_OUTLINE_SCHEMA,
        }
    }
}


SUMMARY_SCHEMA = {
    "type": "object",
    "required": ["detailed_summary", "medium_summary", "condensed_summary"],
    "properties": {
        "detailed_summary": {"type": "string", "minLength": 100, "description": "详细摘要 300-500字"},
        "medium_summary": {"type": "string", "minLength": 30, "description": "中等摘要 100-200字"},
        "condensed_summary": {"type": "string", "minLength": 5, "description": "精简摘要 20-50字"}
    }
}
"""小说静态设定上下文：所有规划、正文和润色共用同一数据源。"""
from services.genre_service import build_genre_rules
from services.cast_service import build_cast_rules


def build_story_context(novel, overrides=None, include_outline=True):
    """按已保存的小说设定构造上下文；overrides 仅用于润色未保存的当前草稿。"""
    if not novel:
        return ''
    overrides = overrides or {}
    setting = overrides.get('setting', novel.setting or '')
    outline = overrides.get('outline', novel.outline or '')
    title = overrides.get('title', novel.title or '')

    parts = [f'【小说标题】\n{title}']
    genre_rules = build_genre_rules(novel)
    if genre_rules:
        parts.append(genre_rules)
    parts.append(f'【世界观设定（已保存设定优先）】\n{setting or "暂未填写，不得自行引入与题材冲突的世界观"}')
    if include_outline:
        label = '短篇完整大纲' if (getattr(novel, 'writing_mode', 'long') or 'long') == 'short' else '主线总纲'
        parts.append(f'【{label}】\n{outline or "暂未填写"}')
    cast_rules = build_cast_rules(novel)
    if cast_rules:
        parts.append(cast_rules)
    parts.append('【上下文优先级】人工保存的人物、世界观和总纲高于模型即兴创作；旧示例、旧测试人物及其他小说数据均不得作为本书设定。')
    return '\n\n'.join(parts)

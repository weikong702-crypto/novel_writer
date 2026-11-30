"""题材库与题材规则生成。

题材不是直接塞进正文的标签，而是转成"主题材定骨架、次题材做点缀"的约束，
再注入总纲/卷纲/章纲/正文的提示词。
"""
import json

from loguru import logger


GENRE_LIBRARY = [
    {
        'key': 'xuanhuan', 'name': '玄幻', 'group': '幻想',
        'description': '架空世界、修炼升级、强者为尊',
        'elements': ['境界/等级体系', '宗门家族势力', '天材地宝', '越级战斗'],
        'avoid': ['现代科技名词', '大段日常恋爱'],
        'pace': '冲突前置，升级与打脸交替，每章至少一个爽点或强悬念',
    },
    {
        'key': 'xianxia', 'name': '仙侠', 'group': '幻想',
        'description': '修真问道、宗门仙途、因果机缘',
        'elements': ['灵根资质', '法宝丹药', '师门传承', '天劫因果'],
        'avoid': ['现代口语俚语', '无代价开挂'],
        'pace': '机缘与危机交替，重视境界代价与师门关系',
    },
    {
        'key': 'dushi', 'name': '都市', 'group': '现实',
        'description': '现代都市、职场商战、异能隐世',
        'elements': ['现实职业细节', '金钱与人情博弈', '隐藏身份'],
        'avoid': ['古代称谓', '脱离法律与常识的暴力'],
        'pace': '事件驱动，强代入，节奏快，少大段设定说明',
    },
    {
        'key': 'kehuan', 'name': '科幻', 'group': '幻想',
        'description': '未来科技、星际文明、硬核设定',
        'elements': ['自洽科技规则', '社会结构变化', '技术代价'],
        'avoid': ['无法解释的魔法', '设定前后矛盾'],
        'pace': '用事件展示设定，避免大段技术说明',
    },
    {
        'key': 'xuanyi', 'name': '悬疑', 'group': '现实',
        'description': '案件推理、信息差、反转',
        'elements': ['线索与误导', '嫌疑人动机', '时间线'],
        'avoid': ['巧合破案', '超自然解释一切'],
        'pace': '每章给新线索或新疑点，章末留钩子',
    },
    {
        'key': 'kongbu', 'name': '恐怖', 'group': '现实',
        'description': '诡异氛围、规则怪谈、心理压迫',
        'elements': ['环境细节', '未知威胁', '生存规则'],
        'avoid': ['直接描写怪物全貌', '用搞笑化解恐怖', '堆砌血腥'],
        'pace': '慢压快放，信息逐步揭示，保持未知感',
    },
    {
        'key': 'lishi', 'name': '历史', 'group': '现实',
        'description': '古代背景、权谋战争、家国天下',
        'elements': ['时代风俗', '官僚制度', '战争后勤'],
        'avoid': ['现代词汇', '违背时代常识'],
        'pace': '以事件推动权谋，重视利益与立场',
    },
    {
        'key': 'youxi', 'name': '游戏', 'group': '幻想',
        'description': '游戏世界、副本任务、玩家博弈',
        'elements': ['职业与技能', '副本机制', '玩家交易'],
        'avoid': ['游戏规则随意更改', '无脑数值碾压'],
        'pace': '任务目标清晰，战斗与收益可见',
    },
    {
        'key': 'wuxian', 'name': '无限流', 'group': '幻想',
        'description': '轮回副本、主神空间、团队求生',
        'elements': ['副本规则', '积分兑换', '队友博弈'],
        'avoid': ['规则解释不清', '主角无代价通关'],
        'pace': '规则—危机—破局循环，章末推进副本进度',
    },
    {
        'key': 'yanqing', 'name': '言情', 'group': '现实',
        'description': '情感关系、误会与成长',
        'elements': ['关系推进', '心理变化', '生活细节'],
        'avoid': ['强行误会', '角色降智'],
        'pace': '情感节点驱动，克制直白抒情',
    },
    {
        'key': 'wuxia', 'name': '武侠', 'group': '幻想',
        'description': '江湖恩怨、门派武学、侠义',
        'elements': ['武功招式', '江湖规矩', '师门恩怨'],
        'avoid': ['修仙式飞天遁地', '现代枪械主导'],
        'pace': '以比武、追踪、复仇等事件推进',
    },
    {
        'key': 'qihuan', 'name': '奇幻', 'group': '幻想',
        'description': '西式魔法、种族王国、史诗冒险',
        'elements': ['魔法体系', '种族关系', '王国政治'],
        'avoid': ['东方修真术语混用', '魔法无代价'],
        'pace': '冒险节点清晰，设定通过冲突呈现',
    },
    {
        'key': 'tongren', 'name': '同人', 'group': '衍生',
        'description': '基于已有作品或世界观二次创作，借原作设定写新故事',
        'elements': ['原作世界观', '原作人物关系', '名场面致敬'],
        'avoid': ['照搬原作主线', '人物严重崩坏', '无视原作核心设定'],
        'pace': '在尊重原作设定的前提下推进新冲突，原创剧情占比要高',
    },
]

GENRE_MAP = {g['key']: g for g in GENRE_LIBRARY}
GENRE_NAME_MAP = {g['name']: g['key'] for g in GENRE_LIBRARY}


def normalize_genre(value):
    """把用户输入的主题材归一化：预设名转 key，自定义文本原样保留"""
    text = (value or '').strip()
    if not text:
        return ''
    if text in GENRE_MAP:
        return text
    return GENRE_NAME_MAP.get(text, text)

ENTITY_TYPE_LABELS = {
    'human': '人物', 'beast': '妖兽', 'spirit': '器灵', 'item': '物品',
    'system': '系统', 'organization': '组织', 'other': '其他',
}
GENDER_LABELS = {
    'male': '男', 'female': '女', 'unknown': '未知', 'none': '无性别',
    'fluid': '可变', 'custom': '自定义',
}


def _load_list(raw):
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return [str(x).strip() for x in data if str(x).strip()] if isinstance(data, list) else []
    except (TypeError, ValueError):
        return []


def list_genres():
    return [{k: g[k] for k in ('key', 'name', 'group', 'description', 'elements', 'avoid', 'pace')}
            for g in GENRE_LIBRARY]


def novel_genre_payload(novel):
    """返回前端展示用的题材结构（主题材允许自定义文本）"""
    sub_keys = _load_list(novel.sub_genres)
    custom = _load_list(novel.custom_tags)
    raw_genre = normalize_genre(novel.genre)
    primary = GENRE_MAP.get(raw_genre)
    return {
        'genre': raw_genre,
        'genre_name': primary['name'] if primary else raw_genre,
        'sub_genres': sub_keys,
        'sub_genre_names': [GENRE_MAP[k]['name'] for k in sub_keys if k in GENRE_MAP],
        'custom_tags': custom,
    }


def validate_selection(genre, sub_genres):
    """校验题材选择是否合法；返回 (ok, message)

    主题材允许自由输入（如“同人”“克苏鲁”“规则怪谈”），只校验长度；
    次题材必须来自预设库，避免拼写错误导致规则失效。
    """
    genre = (genre or '').strip()
    if len(genre) > 30:
        return False, '主题材名称不能超过 30 个字'
    for key in sub_genres or []:
        if key not in GENRE_MAP:
            return False, f'未知次题材：{key}'
        if key == genre:
            return False, '次题材不能与主题材重复'
    return True, ''


def build_genre_rules(novel):
    """把小说题材转成可直接拼进提示词的约束文本；未设置题材返回空串"""
    if not novel:
        return ''
    raw_genre = normalize_genre(getattr(novel, 'genre', ''))
    primary = GENRE_MAP.get(raw_genre)
    sub_keys = _load_list(getattr(novel, 'sub_genres', '[]'))
    custom = _load_list(getattr(novel, 'custom_tags', '[]'))
    subs = [GENRE_MAP[k] for k in sub_keys if k in GENRE_MAP]
    custom_primary = raw_genre if raw_genre and not primary else ''
    if not primary and not custom_primary and not subs and not custom:
        return ''

    lines = ['【题材定位（必须遵守）】']
    if primary:
        lines.append(
            f"- 主题材：{primary['name']}。核心元素：{'、'.join(primary['elements'])}；"
            f"叙事节奏：{primary['pace']}；避免：{'、'.join(primary['avoid'])}。"
        )
        lines.append('- 主题材决定世界观、力量体系、核心矛盾与叙事节奏，不得偏离。')
    if custom_primary:
        lines.append(
            f"- 主题材：{custom_primary}（用户自定义题材）。请围绕该题材的核心气质、常见设定与读者预期展开，"
            f"自行建立自洽的世界观与冲突规则，不得偏移到其他题材。"
        )
        lines.append('- 主题材决定世界观、力量体系、核心矛盾与叙事节奏，不得偏离。')
    if subs:
        for s in subs:
            lines.append(
                f"- 次题材：{s['name']}，只作局部点缀（最多影响 1-2 个元素：{'、'.join(s['elements'][:2])}），"
                f"不得改写主题材的世界观与力量体系。"
            )
    if custom:
        lines.append(f"- 自定义题材标签：{'、'.join(custom)}，仅在合理处自然融入，不得生硬堆砌。")
    lines.append('- 发生题材冲突时以主题材为准；所有题材设定必须通过情节自然呈现，禁止写成说明文。')
    text = '\n'.join(lines)
    logger.debug(f'题材约束已生成: genre={getattr(novel, "genre", "")}, subs={sub_keys}, custom={custom}')
    return text

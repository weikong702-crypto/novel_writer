"""长篇规模推导：把「全书目标字数」换算成合理的总章数与卷数。

长篇单章正文约 2700 字（与 agents/content_agent.TARGET_CHARS 对齐）。
为百万字级长篇提供统一的卷/章规模，避免此前约 40-60 万字封顶、必须手动加卷的问题。
"""

DEFAULT_LONG_TARGET_WORDS = 1_000_000
MIN_LONG_TARGET_WORDS = 100_000
MAX_LONG_TARGET_WORDS = 3_000_000
AVG_CHAPTER_CHARS = 2700
CHAPTERS_PER_VOLUME = 16
MIN_VOLUMES = 3
MAX_VOLUMES = 40


def normalize_long_target_words(value):
    """把输入归一化到合法区间；缺失或非法时回退默认（约 100 万字）。"""
    try:
        words = int(value)
    except (TypeError, ValueError):
        return DEFAULT_LONG_TARGET_WORDS
    if words <= 0:
        return DEFAULT_LONG_TARGET_WORDS
    return max(MIN_LONG_TARGET_WORDS, min(words, MAX_LONG_TARGET_WORDS))


def long_scale(target_words=None):
    """根据全书目标字数推导总章数、卷数与每卷章数。"""
    total_words = normalize_long_target_words(target_words)
    total_chapters = max(1, round(total_words / AVG_CHAPTER_CHARS))
    volumes = max(MIN_VOLUMES, min(MAX_VOLUMES, round(total_chapters / CHAPTERS_PER_VOLUME)))
    chapters_per_volume = max(3, round(total_chapters / volumes))
    return {
        'total_words': total_words,
        'total_chapters': total_chapters,
        'volumes': volumes,
        'chapters_per_volume': chapters_per_volume,
    }


def outline_scale_block(target_words=None):
    """拼到总纲提示词末尾的规模硬约束（优先于模板里的卷数描述）。"""
    scale = long_scale(target_words)
    wan = round(scale['total_words'] / 10000)
    return (
        "\n\n【全书规模硬约束（优先于模板中任何卷数描述）】\n"
        f"本书目标约 {wan} 万字，按单章约 {AVG_CHAPTER_CHARS} 字计，共需约 {scale['total_chapters']} 章。\n"
        f"请规划约 {scale['volumes']} 卷（允许上下浮动 2 卷），每卷约 {scale['chapters_per_volume']} 章，"
        "使全书能支撑到目标篇幅。\n"
        f"- volumes 必须给出约 {scale['volumes']} 卷，每卷 core_event 必须递进升级，严禁重复或换皮凑数。\n"
        f"- key_nodes 至少 {max(20, scale['volumes'] * 2)} 个，覆盖开篇、各卷转折与最终高潮，为长篇逐步展开留足空间。\n"
        "- 不得在开篇解决最终矛盾；结局只能出现在最后一卷。"
    )


def plan_scale_block(target_words=None):
    """拼到分卷提示词末尾的规模硬约束。"""
    scale = long_scale(target_words)
    wan = round(scale['total_words'] / 10000)
    return (
        "\n\n【规模硬约束（优先于模板中任何卷数/章数描述）】\n"
        f"本书目标约 {wan} 万字，共需约 {scale['total_chapters']} 章，"
        f"应规划约 {scale['volumes']} 卷、每卷约 {scale['chapters_per_volume']} 章。\n"
        f"- 各卷 planned_chapters 必须按此规模分配，使全书章节总数接近 {scale['total_chapters']} 章。\n"
        "- 每个大事件都要有足够的铺垫、推进与收束，不得几章草率收尾整卷。"
    )

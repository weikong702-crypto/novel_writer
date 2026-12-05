from services.style_checker import check_ai_flavor


CLEAN_TEXT = (
    "老周推开门，屋里只有一张桌子。桌角压着半张纸条，字迹被水泡开了。\n\n"
    "“谁让你进来的？”身后有人问。\n\n"
    "他没回头，先把纸条收进掌心。“门没锁。”\n\n"
    "对方笑了一声，脚步停在离他三步远的地方。“锁坏了三个月了，你是第一个进来的。”\n\n"
    "老周转过身，看见一个穿灰夹克的男人，手里拎着半瓶啤酒。\n\n"
    "“三个月。”老周重复了一遍，“那这纸条是谁留的？”\n\n"
    "男人没答，仰头喝了一口，喉结动了动。“你要是想找她，明天下午还来。”"
)


AI_TEXT = (
    "空气仿佛都凝固了，时间仿佛静止。他嘴角勾起一抹苦涩的弧度，心中不禁涌起一阵不安。\n\n"
    "然而他知道，这一切才刚刚开始。命运的齿轮已经开始转动，未来的路还很长。\n\n"
    "仿佛在诉说着什么，似乎有什么东西正在暗处窥视。他深吸一口气，眼中闪过一丝坚定。\n\n"
    "真正的挑战才刚刚开始，更大的危机还在等待着他。"
)


def test_clean_text_scores_high():
    result = check_ai_flavor(CLEAN_TEXT)
    assert result['score'] >= 70
    assert result['level'] in ('clean', 'mild')


def test_ai_flavor_detected():
    result = check_ai_flavor(AI_TEXT)
    assert result['score'] < 70
    assert result['hit_total'] >= 5
    labels = {item['label'] for item in result['issues']}
    assert '总结式收束' in labels
    assert '空泛氛围句' in labels
    assert all(item['suggestion'] for item in result['issues'])


def test_short_text_is_skipped():
    result = check_ai_flavor('太短了。')
    assert result['score'] == 100
    assert result['level'] == 'clean'


def test_structural_paragraph_uniformity():
    text = '\n\n'.join([
        '他走进房间，看见桌上放着一只旧杯子，杯口有一道裂纹，杯底还沉着半口凉透的茶。'
        for _ in range(8)
    ])
    result = check_ai_flavor(text)
    labels = {item['label'] for item in result['structural']}
    assert '段落长度过于均匀' in labels
    assert '段首表达重复' in labels


def test_stylometric_metrics_detect_template_text():
    sentence = '然而他缓缓地抬起头，看着窗外的雨，心里想起了昨天的事情。'
    text = '\n\n'.join([sentence for _ in range(24)])
    result = check_ai_flavor(text)
    keys = {item['key'] for item in result['metrics']}
    assert 'sentence_length' in keys
    assert 'connector_start' in keys
    assert 'adverb_di' in keys
    assert result['score'] < 100
    assert all(item['suggestion'] for item in result['metrics'])


def test_ai_flavor_detection_is_deterministic():
    assert check_ai_flavor(AI_TEXT) == check_ai_flavor(AI_TEXT)
    assert check_ai_flavor(CLEAN_TEXT) == check_ai_flavor(CLEAN_TEXT)

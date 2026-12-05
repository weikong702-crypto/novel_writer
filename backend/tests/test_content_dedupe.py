from agents.content_agent import (
    _build_no_repeat_block,
    _condense_if_overcap,
    _cross_chapter_dedupe,
    _is_countdown_hook,
    _opening_head,
    _opening_too_similar,
    _para_similarity_ok,
    _strip_repeated_sentences,
)
from config import db
from models.novel import Novel, Volume
from services.download_service import get_download_filename


PARA_A = '车厢里的空气粘稠得像凝固的油脂，每一次呼吸都带着铁锈般的腥气，压得人抬不起头。'
PARA_A2 = '车厢里的空气粘稠得像凝固的油脂，每一次呼吸都带着铁锈般的腥气，逼得人喘不过气。'


def test_para_similarity_catches_long_copied_span():
    assert _para_similarity_ok(PARA_A2, PARA_A)


def test_strip_repeated_sentences_drops_whole_duplicate_line():
    line = '他缓缓地抬起头，看着窗外的雨，心里想起了昨天的事情。'
    text = '\n'.join([line, line, line])
    result = _strip_repeated_sentences(text, threshold=2)
    assert result.count(line) == 1


def test_cross_chapter_dedupe_never_keeps_duplicate_text():
    previous = [PARA_A + '他握紧方向盘，指节发白。']
    new_text = PARA_A2 + '林默低声骂了一句，伸手去摸怀表。'
    result, ratio, _ = _cross_chapter_dedupe(new_text, previous)
    assert ratio == 1.0
    assert '粘稠' not in result


def test_cross_chapter_dedupe_keeps_new_paragraphs():
    previous = [PARA_A]
    new_text = '站台的电子屏忽然熄灭，只剩下一行缓慢滚动的红色数字。'
    result, ratio, _ = _cross_chapter_dedupe(new_text, previous)
    assert ratio == 0.0
    assert result == new_text


def test_no_repeat_block_covers_all_previous_chapters():
    previous = [
        '第一段的专属开头文字，内容是列车在午夜忽然停下。',
        '第二段的专属开头文字，内容是林默在站台醒来。',
    ]
    block = _build_no_repeat_block(previous)
    assert '第一段的专属' in block
    assert '第二段的专属' in block


def test_download_filename_uses_novel_and_volume_title(app):
    novel = Novel(title='鬼鬼鬼', global_summary='总纲', setting='灵异')
    db.session.add(novel)
    db.session.commit()
    volume = Volume(novel_id=novel.id, volume_number=1, title='夜班公交的最后一班')
    db.session.add(volume)
    db.session.commit()

    assert get_download_filename(novel.id) == '鬼鬼鬼.txt'
    assert get_download_filename(novel.id, volume.id) == '鬼鬼鬼_夜班公交的最后一班.txt'


def test_download_filename_strips_illegal_chars(app):
    novel = Novel(title='我的/小说:测试', global_summary='总纲', setting='现代')
    db.session.add(novel)
    db.session.commit()

    assert get_download_filename(novel.id) == '我的_小说_测试.txt'


# ---------- 新增：开头去模板化 / 钩子多样性 / 长度上限 ----------

def test_opening_head_takes_first_paragraph_normalized():
    text = '林默没等那两分钟走完。\n他冲进了雨里。'
    assert _opening_head(text, 8) == '林默没等那两分钟'


def test_opening_too_similar_catches_linmo_mei_pattern():
    previous = ['林默没等那两分钟走完。他冲进了雨里。']
    new = '林默没回头，身后的脚步声越来越近。'
    assert _opening_too_similar(new, previous) is True


def test_opening_too_similar_allows_different_openings():
    previous = ['林默没等那两分钟走完。他冲进了雨里。']
    new = '旧货市场的顶棚漏了三年没人修，雨水顺着裂缝淌下来。'
    assert _opening_too_similar(new, previous) is False


def test_opening_too_similar_short_text_skipped():
    assert _opening_too_similar('好', ['林默没走。']) is False


def test_is_countdown_hook_detects_digit_and_timer():
    assert _is_countdown_hook('两分钟内它破门而入，林默必须冲出去。') is True
    assert _is_countdown_hook('第三声钟响已至，他必须决定。') is True
    assert _is_countdown_hook('影子挣脱鞋跟扑向阀门。') is False
    assert _is_countdown_hook('下一个，轮到谁了？') is False


def test_condense_skips_model_call_when_under_threshold():
    # 长度在阈值内时直接原样返回，不触发模型调用（无 ollama 也能跑）
    short = '一段不足上限的正文。' * 10  # 远小于 TARGET_MAX*1.08
    out, changed = _condense_if_overcap(short, model='qwen2.5:7b', use_remote=False)
    assert changed is False
    assert out == short

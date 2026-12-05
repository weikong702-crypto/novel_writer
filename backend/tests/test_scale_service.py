"""长篇规模推导测试：目标字数 → 总章数 / 卷数 / 每卷章数。"""
from services.scale_service import (
    DEFAULT_LONG_TARGET_WORDS,
    MAX_LONG_TARGET_WORDS,
    MIN_LONG_TARGET_WORDS,
    long_scale,
    normalize_long_target_words,
    outline_scale_block,
    plan_scale_block,
)


def test_normalize_defaults_and_clamps():
    assert normalize_long_target_words(None) == DEFAULT_LONG_TARGET_WORDS
    assert normalize_long_target_words('abc') == DEFAULT_LONG_TARGET_WORDS
    assert normalize_long_target_words(0) == DEFAULT_LONG_TARGET_WORDS
    assert normalize_long_target_words(10) == MIN_LONG_TARGET_WORDS
    assert normalize_long_target_words(10_000_000) == MAX_LONG_TARGET_WORDS


def test_million_words_scale():
    scale = long_scale(1_000_000)
    assert scale['total_words'] == 1_000_000
    assert scale['total_chapters'] == 370
    assert scale['volumes'] == 23
    assert scale['chapters_per_volume'] == 16


def test_small_target_still_reasonable_volume_count():
    scale = long_scale(300_000)
    assert 3 <= scale['volumes'] <= 40
    assert scale['chapters_per_volume'] >= 3


def test_scale_blocks_carry_target_scale():
    outline = outline_scale_block(1_000_000)
    plan = plan_scale_block(1_000_000)
    for block in (outline, plan):
        assert '100 万' in block
        assert '370' in block

import json

import pytest

from services.genre_service import GENRE_MAP
from services.inspiration_service import (
    GENRE_SEEDS,
    MAX_COUNT,
    build_inspirations,
)


def test_inspirations_are_deterministic():
    first = build_inspirations('xuanhuan', seed=3, count=3)
    second = build_inspirations('xuanhuan', seed=3, count=3)
    assert first == second


def test_different_seed_gives_different_batch():
    first = build_inspirations('dushi', seed=0, count=3)
    second = build_inspirations('dushi', seed=1, count=3)
    assert [c['hook'] for c in first['cards']] != [c['hook'] for c in second['cards']]


@pytest.mark.parametrize('genre', sorted(GENRE_SEEDS))
def test_every_genre_produces_complete_cards(genre):
    payload = build_inspirations(genre, seed=0, count=3)
    assert payload['genre'] == genre
    assert payload['genre_name'] == GENRE_MAP[genre]['name']
    assert len(payload['cards']) == 3
    assert len({card['hook'] for card in payload['cards']}) == 3  # 同批不重复

    tag_pool = set(GENRE_MAP[genre]['elements']) | set(GENRE_SEEDS[genre]['tags'])
    for card in payload['cards']:
        for field in ('title', 'role', 'hook', 'conflict', 'opening', 'pace'):
            assert card[field].strip()
        assert len(card['tags']) == 2
        assert len(set(card['tags'])) == 2
        assert set(card['tags']) <= tag_pool
        assert card['genre'] == genre


def test_unknown_genre_rejected():
    with pytest.raises(ValueError):
        build_inspirations('not_exist')
    with pytest.raises(ValueError):
        build_inspirations('')


def test_invalid_seed_or_count_rejected():
    with pytest.raises(ValueError):
        build_inspirations('xuanhuan', seed='abc')
    with pytest.raises(ValueError):
        build_inspirations('xuanhuan', count='abc')


def test_count_is_clamped():
    assert len(build_inspirations('xuanhuan', count=0)['cards']) == 1
    assert len(build_inspirations('xuanhuan', count=99)['cards']) == MAX_COUNT


def test_inspiration_route(client):
    response = client.get('/api/novels/meta/inspirations?genre=xianxia&seed=2&count=2')
    body = json.loads(response.data.decode('utf-8'))
    assert body['code'] == 200
    assert body['data']['genre'] == 'xianxia'
    assert len(body['data']['cards']) == 2


def test_inspiration_route_rejects_unknown_genre(client):
    response = client.get('/api/novels/meta/inspirations?genre=not_exist')
    body = json.loads(response.data.decode('utf-8'))
    assert body['code'] != 200

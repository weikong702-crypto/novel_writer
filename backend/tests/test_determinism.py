"""AI 输出确定性测试：相同输入必须得到完全相同的输出。"""
from utils import deterministic


def test_build_options_forces_deterministic_sampling():
    options = deterministic.build_options(
        'test:1b', '写一句黄昏',
        {'temperature': 0.9, 'top_p': 0.8, 'top_k': 50, 'num_predict': 128}
    )
    assert options['temperature'] == 0.0
    assert options['top_p'] == deterministic.DETERMINISTIC_OPTIONS['top_p']
    assert options['top_k'] == deterministic.DETERMINISTIC_OPTIONS['top_k']
    assert isinstance(options['seed'], int)
    assert options['num_predict'] == 128


def test_seed_depends_only_on_input():
    assert deterministic.stable_seed('m', 'a') == deterministic.stable_seed('m', 'a')
    assert deterministic.stable_seed('m', 'a') != deterministic.stable_seed('m', 'b')


def test_cache_key_depends_on_prompt_and_options():
    opts = deterministic.build_options('test:1b', '甲')
    assert deterministic.cache_key('test:1b', '甲', opts) == \
        deterministic.cache_key('test:1b', '甲', opts)
    assert deterministic.cache_key('test:1b', '甲', opts) != \
        deterministic.cache_key('test:1b', '乙', opts)


def _stub_generate(monkeypatch, text, counter):
    import utils.helpers as helpers

    class Response:
        status_code = 200

        def json(self):
            counter['n'] += 1
            return {'response': text, 'done': True}

    monkeypatch.setattr(helpers.requests, 'post',
                        lambda url, json=None, timeout=None: Response())


def test_five_repeated_calls_are_identical_and_use_cache(app, monkeypatch):
    counter = {'n': 0}
    _stub_generate(monkeypatch, '黄昏落在楼顶，风把电线吹得嗡嗡响。', counter)

    from services.ai_service import call_ollama

    results = [
        call_ollama(prompt='写一句黄昏', model='test:1b', json_mode=False,
                    extra_options={'num_predict': 32})
        for _ in range(5)
    ]

    assert len(set(results)) == 1, results
    assert counter['n'] == 1, f'5 次相同请求只应穿透模型 1 次，实际 {counter["n"]} 次'


def test_five_repeated_calls_identical_without_cache(app, monkeypatch):
    app.config['AI_CACHE_ENABLED'] = False
    counter = {'n': 0}
    _stub_generate(monkeypatch, '星海将倾，罗盘指北。', counter)

    from services.ai_service import call_ollama

    results = [
        call_ollama(prompt='写一句伏笔', model='test:1b', json_mode=False,
                    extra_options={'num_predict': 32})
        for _ in range(5)
    ]

    assert len(set(results)) == 1, results
    assert counter['n'] == 5


def test_retry_uses_exactly_the_same_sampling_options(app, monkeypatch):
    """空输出后的重试不得提高 num_predict 或更换 seed。"""
    app.config['AI_CACHE_ENABLED'] = False
    import utils.helpers as helpers
    from services import ai_service

    payloads = []
    responses = iter([
        {'response': '', 'done': True},
        {'response': '有效输出', 'done': True},
    ])

    class Response:
        status_code = 200

        def json(self):
            return next(responses)

    def post(url, json=None, timeout=None):
        payloads.append(json)
        return Response()

    monkeypatch.setattr(helpers.requests, 'post', post)
    monkeypatch.setattr(ai_service.time, 'sleep', lambda _: None)
    result = ai_service.call_ollama(
        prompt='固定重试参数', model='test:1b', json_mode=False,
        max_retries=2, extra_options={'num_predict': 32})

    assert result == '有效输出'
    assert len(payloads) == 2
    assert payloads[0]['options'] == payloads[1]['options']
    assert payloads[0]['options']['temperature'] == 0
    assert payloads[0]['options']['num_predict'] == 32

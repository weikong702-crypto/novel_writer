import requests
import json
from flask import current_app
from loguru import logger




def call_ollama_api(endpoint, method='POST', data=None, timeout=None):
    base_url = current_app.config.get('OLLAMA_BASE_URL', 'http://127.0.0.1:11434')
    url = base_url.rstrip('/') + endpoint

    cache_key = None
    if method.lower() != 'get' and endpoint == '/api/generate' and data:
        # think 是 Ollama 请求顶层字段，关闭思考模型的长思维链（放在 options 里无效）
        data = dict(data)
        data.setdefault('think', False)

    if method.lower() != 'get' and endpoint == '/api/generate' and data and data.get('prompt'):
        from utils.deterministic import build_options, cache_key as make_key, get_cached, store_cache

        data = dict(data)
        data['stream'] = False
        data['options'] = build_options(data.get('model', ''), data['prompt'], data.get('options'))
        cache_key = make_key(data.get('model', ''), data['prompt'], data['options'])
        cached = get_cached(cache_key)
        if cached is not None:
            logger.info(f'[确定性] 命中缓存 {cache_key[:12]}')
            return cached, None

    try:
        if method.lower() == 'get':
            res = requests.get(url, timeout=timeout or 10)
        else:
            res = requests.post(url, json=data, timeout=timeout or 300)

        if res.status_code != 200:
            err_text = res.text
            try:
                err_text = res.json().get('error', res.text)
            except Exception:
                pass
            logger.error(f"Ollama API 返回 {res.status_code}: {err_text}")
            return None, err_text

        payload = res.json()
        if cache_key:
            resp_field = payload.get('response', '')
            if resp_field and resp_field.strip():
                store_cache(cache_key, payload)
        return payload, None
    except requests.exceptions.RequestException as e:
        logger.error(f"Ollama API 请求失败: {e}")
        return None, str(e)


def get_ollama_list():
    modle_list, err = call_ollama_api('/api/tags', method='get')
    if modle_list and "models" in modle_list:
        return [model["name"] for model in modle_list["models"]]
    return []



def test_model(model_name):
    """
    测试指定模型是否可用，发送一个简单的生成请求，验证返回是否可解析
    :return: (success: bool, message: str)
    """
    test_prompt = {
        "model": model_name,
        "prompt": "请回复一个 JSON：{\"test\": \"ok\"}，只输出 JSON，不要其他文字。",
        "stream": False,
        "options": {"temperature": 0}
    }
    result, err = call_ollama_api('/api/generate', method='POST', data=test_prompt)
    if result is None:
        return False, f"模型调用失败: {err}"
    response_text  = result.get("response", "")
    try:
        parsed = json.loads(response_text)
        if isinstance(parsed, dict) and parsed["test"] == "ok":
            return True, f"模型 {model_name} 测试成功"
        else:
            return False, f"模型 {model_name} 测试失败"
    except json.JSONDecodeError:
        return False, f"模型 {model_name} 测试失败，返回非 JSON 字符串"
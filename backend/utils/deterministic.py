"""AI 输出确定性控制

所有对模型的调用都必须经过这里生成采样参数：

- 温度固定为 0，top_p / top_k 固定，关闭 mirostat 采样

- seed 由「模型 + 完整提示词」哈希得到，相同输入永远得到相同 seed

- 结果按「模型 + 提示词 + 参数」缓存，重复调用直接返回同一份输出

因此同一输入在同一部署内的输出 100% 一致、可复现。

"""

import hashlib

import json

import os

import threading

from datetime import datetime

from flask import current_app

from loguru import logger

# 固定采样参数：不允许随机性

DETERMINISTIC_OPTIONS = {

    'temperature': 0.0,

    'top_p': 0.95,

    'top_k': 40,

    'repeat_penalty': 1.15,

    'presence_penalty': 0.3,

    'frequency_penalty': 0.3,

    'mirostat': 0,

}

DEFAULT_LENGTH_OPTIONS = {

    'num_predict': int(os.getenv('OLLAMA_NUM_PREDICT', '16384')),

    # 上下文窗口决定显存占用与发热。本项目的章纲+记忆+规则提示词较长，
    # 低于 12k 会直接报 "prompt longer than context length"，因此默认保留 16k；
    # 机器吃力时可用 OLLAMA_NUM_CTX 下调（例如 12288）换取更低温度。
    'num_ctx': int(os.getenv('OLLAMA_NUM_CTX', '16384')),

}

ALLOWED_OVERRIDES = {

    'num_predict', 'num_ctx', 'stop', 'keep_alive', 'seed',

    'repeat_penalty', 'presence_penalty', 'frequency_penalty',

    'num_thread', 'num_gpu',

}

# 降低发热的可选开关（默认不启用，需显式设置环境变量）：

# OLLAMA_NUM_THREAD=6  限制 CPU 线程数，减少 CPU 满载发热

# OLLAMA_NUM_GPU=20    只把部分层放到显卡，其余交给 CPU，显著降低显卡温度

for _env_key, _option_key in (('OLLAMA_NUM_THREAD', 'num_thread'),

                              ('OLLAMA_NUM_GPU', 'num_gpu')):

    _env_value = os.getenv(_env_key)

    if _env_value:

        try:

            DEFAULT_LENGTH_OPTIONS[_option_key] = int(_env_value)

        except ValueError:

            logger.warning(f'环境变量 {_env_key}={_env_value} 不是整数，已忽略')

# Ollama 请求体顶层字段（不属于 options）。

# think=False 关闭 qwen3 等思考模型的思维链：实测 qwen3.5:4b 一句润色

# 思考阶段要 220s 以上，关闭后 <1s，且不影响输出确定性。

# keep_alive 控制模型在显存中的驻留时间：空闲后及时卸载，避免显卡长期满载发热。

OLLAMA_REQUEST_FLAGS = {

    'think': False,

    'keep_alive': os.getenv('OLLAMA_KEEP_ALIVE', '30s'),

}

_lock = threading.Lock()

def stable_seed(*parts) -> int:

    raw = '\x1f'.join(str(p) for p in parts).encode('utf-8')

    return int.from_bytes(hashlib.sha256(raw).digest()[:4], 'big') % (2 ** 31 - 1)

def build_options(model: str, prompt: str, extra_options: dict = None) -> dict:

    """构造确定性采样参数：调用方传入的 temperature/top_p/top_k 一律强制为固定值。"""

    options = dict(DETERMINISTIC_OPTIONS)

    options.update(DEFAULT_LENGTH_OPTIONS)

    options['seed'] = stable_seed(model, prompt)

    for key, value in (extra_options or {}).items():

        if key in ALLOWED_OVERRIDES:

            options[key] = value

        elif key in DETERMINISTIC_OPTIONS:

            logger.debug(f'忽略参数 {key}={value}，已强制为 {options.get(key)}')

        else:

            logger.warning(f'忽略未授权参数 {key}={value}')

    return options

def cache_key(model: str, prompt: str, options: dict) -> str:

    raw = json.dumps(

        {'model': model, 'prompt': prompt, 'options': options},

        ensure_ascii=False, sort_keys=True, separators=(',', ':')

    ).encode('utf-8')

    return hashlib.sha256(raw).hexdigest()

def _cache_dir() -> str:

    if not current_app.config.get('AI_CACHE_ENABLED', True):

        return ''

    path = current_app.config.get('AI_CACHE_DIR')

    if not path:

        path = os.path.join(current_app.root_path, 'ai_cache')

    os.makedirs(path, exist_ok=True)

    return path

def get_cached(key: str):

    directory = _cache_dir()

    if not directory:

        return None

    file_path = os.path.join(directory, f'{key}.json')

    if not os.path.exists(file_path):

        return None

    try:

        with open(file_path, 'r', encoding='utf-8') as f:

            return json.load(f).get('response')

    except (OSError, json.JSONDecodeError) as e:

        logger.warning(f'读取 AI 缓存失败，忽略: {e}')

        return None

def store_cache(key: str, response: dict):

    directory = _cache_dir()

    if not directory:

        return

    file_path = os.path.join(directory, f'{key}.json')

    payload = {'created_at': datetime.now().isoformat(timespec='seconds'), 'response': response}

    tmp_path = f'{file_path}.tmp'

    with _lock:

        try:

            with open(tmp_path, 'w', encoding='utf-8') as f:

                json.dump(payload, f, ensure_ascii=False)

            os.replace(tmp_path, file_path)

        except OSError as e:

            logger.warning(f'写入 AI 缓存失败，忽略: {e}')
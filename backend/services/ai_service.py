from utils.helpers import call_ollama_api, get_ollama_list
import json
import time
import re
import requests
from typing import Optional, Dict, Any, Generator
from flask import current_app, Response, stream_with_context
from loguru import logger
from models import RemoteAPIConfig
from services.remote_ai_service import RemoteAIService
from utils.deterministic import build_options, OLLAMA_REQUEST_FLAGS
from utils.locks import acquire_model_slot, release_model_slot


class AIServiceError(Exception):

    pass

def _cooldown():
    """本地模型每次推理后短暂停顿，给 CPU/GPU 降温，避免风扇长时间满转。"""
    if current_app.config.get('TESTING'):
        return
    seconds = current_app.config.get('AI_CALL_COOLDOWN', 3)
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        seconds = 0
    if seconds > 0:
        time.sleep(seconds)


def call_ollama(
        prompt: str,
        system_prompt: Optional[str] = None,
        schema: Optional[Dict] = None,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_retries: int = 3,
        timeout: int = 600,
        extra_options: Optional[Dict] = None,
        use_remote: bool = False,
        json_mode: bool = True,
        remote_max_tokens: Optional[int] = None,
        lenient: bool = False,
) -> Any:
    """
    通用 AI 调用入口
    - json_mode=True（默认）：要求模型输出 JSON，并按 schema 校验
    - json_mode=False：返回模型原始文本，适用于正文改写、一致性检查等场景
    - 当 use_remote=True 时，使用激活的远程 API 配置
    - lenient=True：schema 校验失败但 JSON 结构可解析时，返回原始 JSON 交给调用方自行归一化，
      适用于一致性检查这类"结构可容错"的场景（避免远程 API 二次调用额外计费）
    """
    if use_remote:
        # 使用远程 API
        active_remote = RemoteAPIConfig.query.filter_by(is_active=True).first()
        if not active_remote:
            raise AIServiceError("没有激活的远程 API 配置，请先在设置中配置并激活")

        remote = RemoteAIService(active_remote)
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        try:
            # max_tokens 只是输出上限、不产生额外费用；配置里留着的 512 会把
            # 结构化输出拦腰截断，表现为“远程 API 结果不符合 JSON 结构”，这里兜底到 2048。
            output_budget = max(remote_max_tokens or 0, active_remote.max_tokens or 0, 2048)
            response_text = remote.chat_completion(
                messages=messages,
                schema=None,
                temperature=0,
                max_tokens=output_budget
            )
        except Exception as e:
            raise AIServiceError(friendly_ai_error(e))

        if not response_text or not response_text.strip():
            raise AIServiceError("远程 API 返回空输出")

        if not json_mode:
            return response_text.strip()

        if schema:
            validated = validate_response(response_text, schema, allow_partial=True)
            if validated is not None:
                return validated
            if lenient:
                fallback = _lenient_fallback(response_text, schema)
                if fallback is not None:
                    return fallback
            raise AIServiceError("远程 API 返回结果不符合要求的 JSON 结构")

        extracted = _extract_json(response_text)
        if extracted is not None:
            return extracted

        raise AIServiceError("远程 API 返回结果无法解析为 JSON")

    # 以下是原有的本地 Ollama 逻辑（保持不变）
    if not model:
        raise AIServiceError("必须指定模型名称，请先通过 /api/ai/models 获取可用模型列表，然后在前端选择")

    full_prompt = _build_prompt(prompt, system_prompt, schema if json_mode else None)
    if not acquire_model_slot():
        raise AIServiceError("显卡仍在处理上一个生成任务，请等当前任务结束后再试")
    try:
        return _run_local_ollama(
            full_prompt=full_prompt, model=model, json_mode=json_mode, schema=schema,
            max_retries=max_retries, timeout=timeout, extra_options=extra_options,
        )
    finally:
        release_model_slot()
        _cooldown()


def _run_local_ollama(full_prompt, model, json_mode, schema, max_retries, timeout, extra_options):
    last_error = None
    format_hint = ''
    for attempt in range(max_retries):
        try:
            logger.info(f"call_ollama #{attempt+1}/{max_retries} model={model}")

            # 所有入口统一强制 temperature=0、固定 seed 与采样参数。
            requested_options = dict(extra_options or {})
            requested_options['temperature'] = 0
            options = build_options(model, full_prompt + format_hint, requested_options)
            # 重试不改变 seed/num_predict 等采样参数；仅在格式失败时追加纠正提示。

            payload = {
                "model": model,
                "prompt": full_prompt + format_hint,
                "stream": False,
                "options": options,
                **OLLAMA_REQUEST_FLAGS,
            }

            result, err = call_ollama_api('/api/generate', method='POST', data=payload,
                                          timeout=timeout or None)
            if result is None:
                friendly = friendly_ai_error(err)
                # 推理崩溃类错误重试通常无效，且会白等几分钟
                if _is_model_crash(err):
                    raise AIServiceError(friendly)
                raise AIServiceError(f"模型调用失败: {friendly}")
            response_text = result.get("response", "")

            if not response_text or not response_text.strip():
                done_reason = result.get("done_reason", "unknown")
                eval_count = result.get("eval_count", 0)
                logger.warning(
                    f"模型 {model} 返回空输出 (done_reason={done_reason}, eval_count={eval_count})，"
                    f"retry #{attempt+1}/{max_retries}"
                )
                if attempt < max_retries - 1:
                    time.sleep(1)
                continue

            if not json_mode:
                return response_text.strip()

            if schema:
                validated = validate_response(response_text, schema)
                if validated is not None:
                    return validated
                if lenient:
                    fallback = _lenient_fallback(response_text, schema)
                    if fallback is not None:
                        logger.warning('模型 JSON 未完全符合 schema，已按宽松模式交给调用方归一化')
                        return fallback
                if attempt < max_retries - 1:
                    format_hint = (
                        '\n\n[格式纠正] 上一次输出不符合要求的 JSON Schema（字段缺失或类型/长度不符）。'
                        '请严格按照上面的 Schema 重新输出，只输出一个完整合法的 JSON，不要任何解释文字。'
                    )
                    logger.warning(
                        f'模型输出不符合 JSON Schema，追加纠正提示后重试 '
                        f'#{attempt+1}/{max_retries}，输出片段: {response_text[:120]}'
                    )
                    time.sleep(0.5)
                    continue
                raise AIServiceError(
                    f'模型输出不符合要求的 JSON 结构（字段缺失或长度不足），'
                    f'输出片段: {response_text[:120]}'
                )

            extracted = _extract_json(response_text)
            if extracted is not None:
                return extracted

            if attempt < max_retries - 1:
                format_hint = (
                    '\n\n[格式纠正] 上一次输出无法解析为 JSON。'
                    '请只输出一个完整合法的 JSON，不要使用 Markdown 代码块，不要输出解释文字。'
                )
                logger.warning(
                    f'模型输出无法解析为 JSON，追加纠正提示后重试 '
                    f'#{attempt+1}/{max_retries}，输出片段: {response_text[:120]}'
                )
                time.sleep(0.5)
                continue

            raise AIServiceError(
                f'模型输出无法解析为 JSON，输出片段: {response_text[:120]}'
            )

        except AIServiceError:
            raise
        except Exception as e:
            last_error = str(e)
            logger.error(f"call_ollama #{attempt+1} 异常: {e}")
            if attempt < max_retries - 1:
                time.sleep(1)

    raise AIServiceError(f"AI 调用失败，已重试 {max_retries} 次: {last_error}")


def _build_prompt(prompt: str, 
                  system_prompt: Optional[str] = None, 
                  schema: Optional[Dict] = None) -> str:

    parts = []
    if system_prompt:
        parts.append(f"[系统指令]\n{system_prompt}\n")
    if schema:
        schema_str = json.dumps(schema, ensure_ascii=False, indent=2)
        parts.append(f"[输出格式要求]\n你必须严格按照以下 JSON Schema 输出，只输出 JSON，不要任何额外文字：\n{schema_str}\n")
    parts.append(f"[用户输入]\n{prompt}")
    parts.append(f"[模型输出]\n")
    return "\n".join(parts)


def validate_response(response_text: str, schema: Dict, allow_partial: bool = False) -> Optional[Any]:
    data = _loads_lenient(response_text)
    if data is None:
        data = _extract_json(response_text)
    if data is None:
        return None

    if _validate_node(data, schema, "$"):
        return data

    # 本地小模型常见偏差：布尔值写成字符串、数字写成字符串、字符串超长等，
    # 先按 schema 做一次温和归一化，再校验，避免整次调用因格式细节失败。
    coerced = _coerce_for_schema(data, schema)
    if coerced is not None and _validate_node(coerced, schema, "$"):
        logger.info('模型 JSON 输出存在格式偏差，已自动归一化后采用')
        return coerced

    normalized = _auto_wrap(data, schema)
    if normalized is not None and _validate_node(normalized, schema, "$"):
        return normalized

    coerced = _coerce_for_schema(normalized, schema) if normalized is not None else None
    if coerced is not None and _validate_node(coerced, schema, "$"):
        logger.info('模型 JSON 输出被包装并归一化后采用')
        return coerced

    unwrapped = _unwrap_array(data, schema)
    if unwrapped is not None and _validate_node(unwrapped, schema, "$"):
        logger.info('模型 JSON 输出被拆包为数组后采用')
        return unwrapped

    if allow_partial:
        # 远程 API 单次计费、不重试：模型偶尔漏掉一两个字段（如卷号、卷名），
        # 但主体内容可用，补空值后继续，避免把整份有效结果丢弃。
        base = normalized if normalized is not None else data
        filled = _fill_missing_required(base, schema)
        if filled is not None and _validate_node(filled, schema, "$") and _has_signal(filled, schema):
            logger.warning('远程输出缺少部分字段，已补空值后采用')
            return filled

    return None


_PARTIAL_DEFAULTS = {
    'string': '',
    'array': [],
    'boolean': False,
    'integer': 0,
    'number': 0,
    'object': {},
}


def _fill_missing_required(data: Any, schema: Dict) -> Optional[Any]:
    """把缺失的必填字段补成类型安全的空值，保留已生成的有效内容。

    数组元素无法补齐时（例如伏笔条目缺 description）直接丢弃该条，
    而不是让整次远程调用失败；顶层仍要求至少有一个有效字段。
    """
    if schema.get('type') != 'object':
        return None
    if isinstance(data, list):
        # 模型直接返回了数组：按必填的数组字段包一层，再做补齐/清洗
        key = _wrap_target(schema)
        if not key:
            return None
        data = {key: data}
    if not isinstance(data, dict):
        return None

    properties = schema.get('properties', {})
    missing = []
    filled = dict(data)
    for key in schema.get('required', []):
        if key in filled:
            continue
        field_schema = properties.get(key) or {}
        default = _PARTIAL_DEFAULTS.get(field_schema.get('type'))
        if default is None:
            return None
        filled[key] = default
        missing.append(key)
    if missing:
        logger.info(f'远程输出缺失必填字段 {missing}，补空值后继续')

    for key, field_schema in properties.items():
        if key not in filled:
            continue
        value = filled[key]
        if isinstance(value, dict) and field_schema.get('type') == 'object':
            nested = _fill_missing_required(value, field_schema)
            if nested is not None:
                filled[key] = nested
        elif isinstance(value, list) and field_schema.get('type') == 'array':
            items_schema = field_schema.get('items') or {}
            if items_schema.get('type') != 'object':
                continue
            kept = []
            for item in value:
                fixed = _fill_missing_required(item, items_schema)
                if fixed is None or not _has_signal(fixed, items_schema):
                    continue
                # 补齐后仍是空字符串的必填字段说明这条本来就没写，直接丢弃
                if any(isinstance(fixed.get(key), str) and not fixed.get(key).strip()
                       for key in items_schema.get('required', [])):
                    continue
                kept.append(fixed)
            if len(kept) != len(value):
                logger.info(f'远程输出 {key} 有 {len(value) - len(kept)} 条缺少关键字段，已丢弃')
            filled[key] = kept

    return filled


def _wrap_target(schema: Dict) -> Optional[str]:
    """对象 schema 中可承接裸数组的字段名（优先必填数组字段）。"""
    properties = schema.get('properties', {})
    for key in schema.get('required', []):
        if (properties.get(key) or {}).get('type') == 'array':
            return key
    for key, field_schema in properties.items():
        if (field_schema or {}).get('type') == 'array':
            return key
    return None


def _has_signal(data: Any, schema: Dict) -> bool:
    """归一化后若关键字段全为空，说明模型没真产出内容，不能当成功。"""
    if not isinstance(data, dict):
        return True
    properties = schema.get('properties', {})
    for key in schema.get('required', []):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return True
        if isinstance(value, list) and value:
            return True
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value:
            return True
        if isinstance(value, dict) and value:
            return True
    return False


def _lenient_fallback(response_text: str, schema: Dict) -> Optional[Any]:
    """宽松兜底：只要求 JSON 能解析且容器类型大致正确，字段细节交给调用方归一化。"""
    data = _loads_lenient(response_text)
    if data is None:
        data = _extract_json(response_text)
    if data is None:
        return None
    expected = schema.get('type') if isinstance(schema, dict) else None
    if expected == 'object' and not isinstance(data, dict):
        wrapped = _auto_wrap(data, schema) if isinstance(data, list) else None
        return wrapped
    if expected == 'array' and not isinstance(data, list):
        return _unwrap_array(data, schema)
    return data


def _is_model_crash(err: Any) -> bool:
    text = str(err or '').lower()
    return any(token in text for token in (
        'cuda', 'illegal memory access', 'out of memory', 'oom',
        'an error was encountered while running the model',
    ))


def friendly_ai_error(err: Any) -> str:
    """把底层模型/网络错误转换成用户能看懂、能操作的中文提示。"""
    text = str(err or '').strip()
    lowered = text.lower()
    if _is_model_crash(lowered):
        return (
            '本地模型推理崩溃了（显存不足或显卡驱动异常）。'
            '请先重启 Ollama 服务（托盘退出后重新打开），或改用更小的模型；'
            '也可以在模型选择处切换到远程 API 后重试。'
        )
    if 'connection refused' in lowered or 'failed to establish' in lowered:
        return '连接不上本地 Ollama 服务，请确认 Ollama 已启动（默认 http://127.0.0.1:11434）。'
    if 'timed out' in lowered or 'timeout' in lowered:
        return '模型响应超时，通常是模型过大或显存不足导致，请换更小的模型或稍后重试。'
    if 'not found' in lowered and 'model' in lowered:
        return '没有找到指定的模型，请在 Ollama 中先下载该模型，或重新选择可用模型。'
    if 'unauthorized' in lowered or '401' in lowered or 'invalid api key' in lowered:
        return '远程 API 鉴权失败，请到设置页检查 API Key 是否有效。'
    return text or '模型调用失败，请稍后重试'


def _sanitize_json_text(text: str) -> str:
    """清理模型输出里常见的非标准 JSON 噪声（BOM、零宽字符、尾逗号）"""
    text = (text or '').replace('\ufeff', '').replace('\u200b', '').strip()
    return re.sub(r',\s*([}\]])', r'\1', text)


def _loads_lenient(text: str) -> Optional[Any]:
    """宽松解析：允许字符串中出现未转义换行等控制字符"""
    cleaned = _sanitize_json_text(text)
    if not cleaned:
        return None
    try:
        return json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        return None


def _coerce_for_schema(value: Any, schema: Dict) -> Optional[Any]:
    """按 schema 归一化常见格式偏差；无法安全修复时返回 None"""
    if not isinstance(schema, dict):
        return value

    expected = schema.get('type')

    if expected == 'object':
        if not isinstance(value, dict):
            return None
        properties = schema.get('properties', {})
        coerced = {}
        for key, item in value.items():
            field_schema = properties.get(key)
            if field_schema:
                fixed = _coerce_for_schema(item, field_schema)
                if fixed is None:
                    if key in schema.get('required', []):
                        return None
                    continue
                coerced[key] = fixed
            else:
                coerced[key] = item
        for key in schema.get('required', []):
            if key not in coerced:
                field_schema = properties.get(key) or {}
                if field_schema.get('type') == 'array':
                    # 模型有时用别的字段名装数组（如 characters 写成 character_states），
                    # 只有一个额外数组时按必填字段处理，避免整份结果被清空。
                    spare = [v for k, v in value.items()
                             if k not in properties and isinstance(v, list)]
                    if len(spare) == 1:
                        pushed = _coerce_for_schema(spare[0], field_schema)
                        if pushed is not None:
                            coerced[key] = pushed
                            continue
                default = _default_for_schema(field_schema)
                if default is None:
                    return None
                coerced[key] = default
        return coerced

    if expected == 'array':
        if not isinstance(value, list):
            # 模型偶尔只返回一个元素，按单元素数组处理
            items_schema = schema.get('items')
            fixed_single = _coerce_for_schema(value, items_schema) if items_schema else value
            return [fixed_single] if fixed_single is not None else None
        items_schema = schema.get('items')
        if not items_schema:
            return value
        coerced_items = []
        for item in value:
            fixed = _coerce_for_schema(item, items_schema)
            if fixed is None:
                continue
            coerced_items.append(fixed)
        return coerced_items

    if expected == 'boolean':
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in ('true', '1', 'yes', 'y', '是', '有'):
                return True
            if normalized in ('false', '0', 'no', 'n', '否', '无'):
                return False
        return None

    if expected == 'integer':
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str):
            try:
                return int(float(value.strip()))
            except ValueError:
                return None
        return None

    if expected == 'number':
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                return None
        return None

    if expected == 'string':
        if isinstance(value, list):
            # 常见偏差：emotional_tone 之类字段模型返回了字符串数组
            value = '、'.join(str(item) for item in value if item is not None)
        elif isinstance(value, dict):
            value = json.dumps(value, ensure_ascii=False)
        if isinstance(value, bool):
            value = 'true' if value else 'false'
        text = str(value).strip()
        enum = schema.get('enum')
        if enum and text not in enum:
            matched = _match_enum(text, enum)
            if matched is None:
                return None
            text = matched
        min_len = schema.get('minLength')
        if min_len is not None and len(text) < min_len:
            return None
        max_len = schema.get('maxLength')
        if max_len is not None:
            text = text[:max_len]
        return text

    return value


ENUM_SYNONYMS = {
    'critical': ('critical', '严重', '致命', '高', 'high'),
    'warning': ('warning', '警告', '中', 'medium', 'moderate'),
    'note': ('note', '提示', '建议', '低', 'low', 'info'),
    'character': ('character', '人物', '角色'),
    'setting': ('setting', '设定', '世界观'),
    'timeline': ('timeline', '时间线', '时间'),
    'name': ('name', '姓名', '名字'),
    'event': ('event', '事件', '情节'),
}


def _match_enum(text: str, enum: list) -> Optional[str]:
    lowered = text.strip().lower()
    for option in enum:
        if lowered == str(option).lower():
            return option
    for option in enum:
        synonyms = ENUM_SYNONYMS.get(str(option), (str(option),))
        if any(word.lower() in lowered for word in synonyms):
            return option
    return None


def _auto_wrap(data: Any, schema: Dict) -> Optional[Any]:
    """当模型输出数组但 schema 要求对象时，尝试自动包装。"""
    if not isinstance(data, list):
        return None
    if schema.get('type') != 'object':
        return None

    required = schema.get('required', [])
    properties = schema.get('properties', {})

    for field in required:
        field_schema = properties.get(field, {})
        if field_schema.get('type') == 'array':
            wrapped = {field: data}
            if _validate_node(wrapped, schema, "$"):
                return wrapped

    for field, field_schema in properties.items():
        if field_schema.get('type') == 'array' and field not in required:
            wrapped = {field: data}
            if _validate_node(wrapped, schema, "$"):
                return wrapped

    return None


def _default_for_schema(field_schema: Dict) -> Optional[Any]:
    """必填字段缺失时，对布尔/数组给出安全默认值，其余情况视为不可修复。"""
    expected = field_schema.get('type')
    if expected == 'boolean':
        return False
    if expected == 'array':
        return []
    return None


def _unwrap_array(data: Any, schema: Dict) -> Optional[Any]:
    """当 schema 要求数组但模型返回 {"items": [...]} 这类对象时，取出其中的数组。"""
    if not isinstance(data, dict) or schema.get('type') != 'array':
        return None
    for key in ('items', 'issues', 'suggestions', 'results', 'data', 'list'):
        value = data.get(key)
        if isinstance(value, list):
            return value
    lists = [value for value in data.values() if isinstance(value, list)]
    if len(lists) == 1:
        return lists[0]
    return None


def _validate_node(value, schema, path):
    expected_type = schema.get('type')
    if expected_type and not _check_type(value, expected_type):
        logger.warning(f"[{path}] 类型错误，期望 {expected_type}，实际 {type(value).__name__}")
        return False

    if expected_type == 'string':
        min_len = schema.get('minLength')
        if min_len is not None and len(value) < min_len:
            logger.warning(f"[{path}] 字符串太短: {len(value)} < minLength={min_len}, 值='{value[:50]}...'")
            return False
        max_len = schema.get('maxLength')
        if max_len is not None and len(value) > max_len:
            logger.warning(f"[{path}] 字符串太长: {len(value)} > maxLength={max_len}")
            return False

    if expected_type == 'array':
        min_items = schema.get('minItems')
        if min_items is not None and len(value) < min_items:
            logger.warning(f"[{path}] 数组元素太少: {len(value)} < minItems={min_items}")
            return False
        max_items = schema.get('maxItems')
        if max_items is not None and len(value) > max_items:
            logger.warning(f"[{path}] 数组元素太多: {len(value)} > maxItems={max_items}")
            return False
        items_schema = schema.get('items')
        if items_schema:
            for i, item in enumerate(value):
                if not _validate_node(item, items_schema, f"{path}[{i}]"):
                    return False

    if expected_type == 'object':
        required = schema.get('required', [])
        for field in required:
            if field not in value:
                logger.warning(f"[{path}] 缺少必填字段: {field}")
                return False
        properties = schema.get('properties', {})
        for field, field_schema in properties.items():
            if field in value:
                if not _validate_node(value[field], field_schema, f"{path}.{field}"):
                    return False

    return True

def _extract_json(text: str) -> Optional[Any]:
    if not text or not text.strip():
        return None

    text = _sanitize_json_text(text)

    # 1. 尝试直接解析（允许字符串内出现未转义换行等控制字符）
    loaded = _loads_lenient(text)
    if loaded is not None:
        return loaded

    # 2. 剥离 ```json ... ``` 或 ``` ... ``` 代码块
    fence_match = re.search(r'```(?:json)?\s*([\s\S]*?)```', text, re.IGNORECASE)
    if fence_match:
        fence_content = fence_match.group(1).strip()
        loaded = _loads_lenient(fence_content)
        if loaded is not None:
            return loaded
        text = fence_content

    # 3. 用括号配对提取第一个完整的 JSON 值（对象或数组）
    for start_char in ['{', '[']:
        start_idx = text.find(start_char)
        if start_idx == -1:
            continue

        depth = 0
        in_string = False
        escape_next = False

        for i in range(start_idx, len(text)):
            ch = text[i]

            if escape_next:
                escape_next = False
                continue
            if ch == '\\' and in_string:
                escape_next = True
                continue
            if ch == '"':
                in_string = not in_string
                continue
            if in_string:
                continue

            if ch == start_char:
                depth += 1
            elif ch == ('}' if start_char == '{' else ']'):
                depth -= 1
                if depth == 0:
                    candidate = text[start_idx:i+1]
                    loaded = _loads_lenient(candidate)
                    if loaded is not None:
                        return loaded
                    break

    return _repair_truncated_json(text)


def _close_json_fragment(fragment: str) -> str:
    """给被截断的 JSON 片段补齐引号和闭合括号。"""
    stack = []
    in_string = False
    escaped = False
    for ch in fragment:
        if in_string:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in '{[':
            stack.append(ch)
        elif ch in '}]':
            if stack:
                stack.pop()

    result = fragment + ('"' if in_string else '')
    result = re.sub(r'[,\s]+$', '', result)
    for opener in reversed(stack):
        result += '}' if opener == '{' else ']'
    return result


def _repair_truncated_json(text: str) -> Optional[Any]:
    """模型输出被 num_predict 截断时，尽量救回一个可用的 JSON 值。

    做法：先补齐引号/括号尝试解析；仍失败则从尾部按逗号/开括号逐段回退，
    每次重试，直到能解析或没有可回退的位置。
    """
    if not text:
        return None
    fragment = text.strip()
    fence = re.search(r'```(?:json)?\s*([\s\S]*)```', fragment, re.IGNORECASE)
    if fence:
        fragment = fence.group(1).strip()
    else:
        fragment = re.sub(r'^```(?:json)?\s*', '', fragment, flags=re.IGNORECASE).strip()
        fragment = re.sub(r'```$', '', fragment).strip()

    start = min([pos for pos in (fragment.find('{'), fragment.find('[')) if pos >= 0], default=-1)
    if start < 0:
        return None
    fragment = fragment[start:]

    for _ in range(40):
        candidate = _close_json_fragment(fragment)
        try:
            return json.loads(candidate, strict=False)
        except json.JSONDecodeError:
            cut = max(fragment.rfind(','), fragment.rfind('{'), fragment.rfind('['))
            if cut <= 0:
                return None
            fragment = fragment[:cut]
    return None


def _check_type(value, expected_type) -> bool:
    type_map = {
        'string': str,
        'integer': int,
        'number': (int, float),
        'boolean': bool,
        'array': list,
        'object': dict,
    }
    if isinstance(expected_type, list):
        return any(_check_type(value, t) for t in expected_type)
    target = type_map.get(expected_type)
    if target is None:
        return True
    return isinstance(value, target)


def iter_ollama_text(
        prompt: str,
        model: str,
        extra_options: Optional[Dict] = None,
        timeout: int = 600,
) -> Generator[str, None, None]:
    """流式调用本地 Ollama，逐片段 yield 正文文本（思考内容不输出）。

    与 call_ollama 使用同一套确定性参数（温度 0、固定 seed）。
    流式生成期间独占显卡闸门，避免与流水线等其他任务并发把显存打满。
    """
    if not model:
        raise AIServiceError("必须指定模型名称")
    if not acquire_model_slot():
        raise AIServiceError("显卡仍在处理上一个生成任务，请等当前任务结束后再试")
    try:
        yield from _iter_ollama_text_inner(prompt, model, extra_options, timeout)
    finally:
        release_model_slot()
        _cooldown()


def _iter_ollama_text_inner(
        prompt: str,
        model: str,
        extra_options: Optional[Dict] = None,
        timeout: int = 600,
) -> Generator[str, None, None]:
    options = build_options(model, prompt, extra_options or {})
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": True,
        "options": options,
        **OLLAMA_REQUEST_FLAGS,
    }

    ollama_url = current_app.config.get('OLLAMA_BASE_URL', 'http://127.0.0.1:11434')
    try:
        r = requests.post(
            f"{ollama_url}/api/generate",
            json=payload,
            stream=True,
            timeout=timeout,
            headers={'Connection': 'close', 'Accept': 'text/event-stream'},
            verify=False,
        )
    except requests.exceptions.RequestException as e:
        raise AIServiceError(f"模型流式调用失败: {e}")

    if r.status_code != 200:
        body = r.text[:500]
        logger.error(f"iter_ollama_text HTTP {r.status_code}: {body}")
        raise AIServiceError(f"模型流式调用失败: HTTP {r.status_code} {body}")

    try:
        for line in r.iter_lines(decode_unicode=True):
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            if 'error' in obj:
                raise AIServiceError(f"模型返回错误: {obj['error']}")

            chunk_text = obj.get('response', '')
            if chunk_text:
                yield chunk_text

            if obj.get('done'):
                if obj.get('done_reason') == 'length':
                    logger.warning("iter_ollama_text 达到 num_predict 上限被截断，请检查单段长度设置")
                return
    except requests.exceptions.RequestException as e:
        raise AIServiceError(f"模型流式读取中断: {e}")
    finally:
        r.close()


def stream_ollama(
        prompt: str,
        system_prompt: Optional[str] = None,
        model: Optional[str] = None,
        timeout: int = 600,
        extra_options: Optional[Dict] = None,
) -> Generator[str, None, None]:
    """流式调用本地 Ollama，逐 token  yielded as SSE lines"""
    if not model:
        raise AIServiceError("必须指定模型名称")

    full_prompt = _build_prompt(prompt, system_prompt, schema=None)

    options = build_options(model, full_prompt, extra_options or {})

    payload = {
        "model": model,
        "prompt": full_prompt,
        "stream": True,
        "options": options,
        **OLLAMA_REQUEST_FLAGS,
    }

    ollama_url = current_app.config.get('OLLAMA_BASE_URL', 'http://127.0.0.1:11434')
    try:
        r = requests.post(
            f"{ollama_url}/api/generate",
            json=payload,
            stream=True,
            timeout=timeout,
            headers={'Connection': 'close', 'Accept': 'text/event-stream'},
            verify=False,
        )
    except requests.exceptions.RequestException as e:
        logger.error(f"stream_ollama connect fail: {e}")
        yield f"data: {json.dumps({'error': str(e)})}\n\n"
        return

    if r.status_code != 200:
        body = r.text[:500]
        logger.error(f"stream_ollama HTTP {r.status_code}: {body}")
        yield f"data: {json.dumps({'error': f'HTTP {r.status_code}: {body}'})}\n\n"
        return

    try:
        got_text = False
        for line in r.iter_lines(decode_unicode=True):
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            if 'error' in obj:
                logger.error(f"stream_ollama server error: {obj['error']}")
                yield f"data: {json.dumps({'error': obj['error']})}\n\n"
                return

            thinking_text = obj.get('thinking', '')
            if thinking_text:
                yield f"data: {json.dumps({'thinking': thinking_text})}\n\n"

            chunk_text = obj.get('response', '')
            if chunk_text:
                got_text = True
                yield f"data: {json.dumps({'token': chunk_text})}\n\n"

            if obj.get('done'):
                stats = {k: obj.get(k) for k in ('done_reason', 'eval_count', 'eval_duration', 'total_duration') if k in obj}
                if not got_text:
                    logger.error(f"stream_ollama 未产出正文 done_reason={stats.get('done_reason')}")
                    yield f"data: {json.dumps({'error': '模型没有返回正文，请更换模型或减少提示词'})}\n\n"
                    return
                yield f"data: {json.dumps({'done': True, **stats})}\n\n"
                return
    except requests.exceptions.ReadTimeout:
        logger.error("stream_ollama ReadTimeout")
        yield f"data: {json.dumps({'error': 'Read timeout'})}\n\n"
    except Exception as e:
        logger.error(f"stream_ollama stream error: {e}")
        yield f"data: {json.dumps({'error': str(e)})}\n\n"
    finally:
        r.close()


def make_stream_response(generator: Generator[str, None, None]) -> Response:
    """把 SSE generator 包装成 Flask Response"""
    return Response(
        stream_with_context(generator),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
            'Connection': 'keep-alive',
        }
    )
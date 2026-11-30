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


class AIServiceError(Exception):

    pass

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
) -> Any:
    """
    通用 AI 调用入口
    - json_mode=True（默认）：要求模型输出 JSON，并按 schema 校验
    - json_mode=False：返回模型原始文本，适用于正文改写、一致性检查等场景
    - 当 use_remote=True 时，使用激活的远程 API 配置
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
            response_text = remote.chat_completion(
                messages=messages,
                schema=None,
                temperature=0,
                max_tokens=remote_max_tokens or active_remote.max_tokens
            )
        except Exception as e:
            raise AIServiceError(f"远程 API 调用失败: {str(e)}")

        if not response_text or not response_text.strip():
            raise AIServiceError("远程 API 返回空输出")

        if not json_mode:
            return response_text.strip()

        if schema:
            validated = validate_response(response_text, schema)
            if validated is not None:
                return validated
            raise AIServiceError("远程 API 返回结果不符合 schema 要求")

        extracted = _extract_json(response_text)
        if extracted is not None:
            return extracted

        raise AIServiceError("远程 API 返回结果无法解析为 JSON")

    # 以下是原有的本地 Ollama 逻辑（保持不变）
    if not model:
        raise AIServiceError("必须指定模型名称，请先通过 /api/ai/models 获取可用模型列表，然后在前端选择")

    full_prompt = _build_prompt(prompt, system_prompt, schema if json_mode else None)
    last_error = None
    for attempt in range(max_retries):
        try:
            logger.info(f"call_ollama #{attempt+1}/{max_retries} model={model}")

            # 所有入口统一强制 temperature=0、固定 seed 与采样参数。
            requested_options = dict(extra_options or {})
            requested_options['temperature'] = 0
            options = build_options(model, full_prompt, requested_options)
            # 重试只重复同一请求，不得改变 seed、num_predict 或采样参数。

            payload = {
                "model": model,
                "prompt": full_prompt,
                "stream": False,
                "options": options,
                **OLLAMA_REQUEST_FLAGS,
            }

            result, err = call_ollama_api('/api/generate', method='POST', data=payload,
                                          timeout=timeout or None)
            if result is None:
                raise AIServiceError(f"模型调用失败: {err}")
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
                # 采样参数固定，重试只会得到同样的输出，直接报错
                raise AIServiceError(
                    f'模型输出不符合要求的 JSON 结构（字段缺失或长度不足），'
                    f'输出片段: {response_text[:120]}'
                )

            extracted = _extract_json(response_text)
            if extracted is not None:
                return extracted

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


def validate_response(response_text: str, schema: Dict) -> Optional[Any]:
    try:
        data = json.loads(response_text.strip())
    except json.JSONDecodeError:
        extracted = _extract_json(response_text)
        if extracted is not None:
            data = extracted
        else:
            return None

    if not _validate_node(data, schema, "$"):
        data = _auto_wrap(data, schema)
        if data is None or not _validate_node(data, schema, "$"):
            return None

    return data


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

    text = text.strip()

    # 1. 尝试直接 json.loads
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 2. 剥离 ```json ... ``` 或 ``` ... ``` 代码块
    fence_match = re.search(r'```(?:json)?\s*([\s\S]*?)```', text, re.IGNORECASE)
    if fence_match:
        fence_content = fence_match.group(1).strip()
        try:
            return json.loads(fence_content)
        except json.JSONDecodeError:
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
                    try:
                        return json.loads(candidate)
                    except json.JSONDecodeError:
                        break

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
    """
    if not model:
        raise AIServiceError("必须指定模型名称")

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
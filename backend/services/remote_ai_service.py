import json
import time
import requests
from loguru import logger
from models import RemoteAPIConfig

class RemoteAIService:
    def __init__(self, config: RemoteAPIConfig = None):
        if config is None:
            config = RemoteAPIConfig.query.filter_by(is_active=True).first()
        if not config:
            raise ValueError("没有可用的远程 API 配置")
        self.config = config

    def _request(self, payload: dict) -> dict:
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json"
        }
        url = f"{self.config.api_base.rstrip('/')}/chat/completions"
        # 远程链路偶发连接重置/读超时（正文/修改建议长上下文时更明显），
        # 这里做有限次重试：连接类错误和 5xx 退避重试，4xx 直接抛出。
        max_attempts = 3
        last_exc = None
        for attempt in range(1, max_attempts + 1):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=120)
                if resp.status_code >= 500 and attempt < max_attempts:
                    time.sleep(1.5 * attempt)
                    continue
                resp.raise_for_status()
                return resp.json()
            except requests.exceptions.HTTPError as e:
                detail = ""
                try:
                    detail = resp.json().get("error", {}).get("message", resp.text[:200])
                except Exception:
                    detail = resp.text[:200]
                raise RuntimeError(f"API 请求失败 (HTTP {resp.status_code}): {detail}")
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
                last_exc = e
                if attempt < max_attempts:
                    time.sleep(1.5 * attempt)
                    continue
                if isinstance(e, requests.exceptions.Timeout):
                    raise TimeoutError("远程 API 请求超时")
                raise ConnectionError("无法连接到远程 API 服务器")
            except Exception as e:
                raise RuntimeError(f"未知错误: {str(e)}")
        # 理论上不会走到这里
        raise RuntimeError(f"远程 API 请求失败: {last_exc}")

    def chat_completion(self, messages: list, schema: dict = None,
                        temperature: float = None, max_tokens: int = None) -> str:
        from utils.deterministic import stable_seed, cache_key, get_cached, store_cache

        max_tokens = max_tokens or self.config.max_tokens
        key = cache_key(
            f'remote:{self.config.model}',
            json.dumps(messages, ensure_ascii=False, sort_keys=True),
            {'schema': schema is not None, 'max_tokens': max_tokens}
        )
        cached = get_cached(key)
        if cached is not None:
            if not isinstance(cached, str):
                cached = json.dumps(cached, ensure_ascii=False)
            if schema:
                return json.loads(cached)
            return cached

        payload = {
            "model": self.config.model,
            "messages": messages,
            # 固定采样参数，禁止输出随机波动
            "temperature": 0,
            "top_p": 1,
            "seed": stable_seed(self.config.model,
                                json.dumps(messages, ensure_ascii=False, sort_keys=True)),
            "max_tokens": max_tokens
        }
        if schema:
            payload["response_format"] = {"type": "json_object"}
        data = self._request(payload)
        content = data["choices"][0]["message"]["content"]
        store_cache(key, content)
        if schema:
            return json.loads(content)
        return content

    @staticmethod
    def fetch_available_models(api_base: str, api_key: str) -> list:
        """从 API 获取可用模型列表（用于前端下拉选择）"""
        headers = {"Authorization": f"Bearer {api_key}"}
        url = f"{api_base.rstrip('/')}/models"
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            models = data.get("data", [])
            # 过滤出可用的聊天模型（通常包含 "gpt"、"deepseek" 等关键字）
            return [m["id"] for m in models if "id" in m]
        except Exception as e:
            raise RuntimeError(f"获取模型列表失败: {str(e)}")
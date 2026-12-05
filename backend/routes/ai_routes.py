
from utils.helpers import test_model, get_ollama_list
from flask import request, jsonify, abort, current_app
import requests
from utils.response import success, error
from routes import ai_bp
from services.ai_service import call_ollama, AIServiceError, validate_response, stream_ollama, make_stream_response
from loguru import logger


@ai_bp.route('/models', methods=['GET'])
def list_models():
    """
    获取 Ollama 模型列表
    :return: 响应 JSON 或 None
    """
    modle_list = get_ollama_list()
    if modle_list:
        return success(modle_list)
    else:
        return error("获取模型列表失败")


@ai_bp.route('/test-model', methods=['POST'])
def test_selected_model():
    """
    测试指定模型是否可用
    :return: 响应 JSON 或 None
    """
    data = request.get_json(silent=True) or {}
    if "model" not in data:
        return error("请求体中缺少 model 参数")
    model_name = data["model"]
    ok, ms= test_model(model_name)
    if ok:
        return success(ms)
    else:
        return error(ms)
    

@ai_bp.route('/unload', methods=['POST'])
def unload_models():
    """立即把本地模型从显存卸载，风扇/温度可马上降下来。"""
    base_url = current_app.config.get('OLLAMA_BASE_URL', 'http://127.0.0.1:11434')
    models = get_ollama_list()
    unloaded = []
    try:
        for name in models:
            requests.post(
                f"{base_url.rstrip('/')}/api/generate",
                json={'model': name, 'keep_alive': 0},
                timeout=20,
            )
            unloaded.append(name)
    except requests.exceptions.RequestException as e:
        return error(f'卸载失败，请确认 Ollama 正在运行: {e}')
    return success({'unloaded': unloaded}, '已释放显存')


@ai_bp.route('/generate', methods=['POST'])
def ai_generate():
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    if not model:
        return error('必须指定模型', code=40001)
    prompt = data.get('prompt')
    if not prompt:
        return error('必须指定 prompt 参数', code=40002)
    try:
        result = call_ollama(
            prompt=prompt,
            system_prompt=data.get('system_prompt'),
            schema=data.get('schema'),
            model=model,
            use_remote=data.get('use_remote', False),
            json_mode=data.get('json_mode', True)
        )
        return success(result)
    except AIServiceError as e:
        return error(str(e), code=500)


@ai_bp.route('/stream', methods=['POST'])
def ai_stream():
    """流式文本生成，SSE 协议"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    if not model:
        return error('必须指定模型', code=40001)
    prompt = data.get('prompt')
    if not prompt:
        return error('必须指定 prompt 参数', code=40002)

    use_remote = data.get('use_remote', False)
    if use_remote:
        return error('远程 API 暂不支持流式输出', code=400)

    gen = stream_ollama(
        prompt=prompt,
        system_prompt=data.get('system_prompt'),
        model=model,
        timeout=data.get('timeout', 600),
    )
    return make_stream_response(gen)
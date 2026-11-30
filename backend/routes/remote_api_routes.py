from flask import request
from utils.response import success, error
from models import RemoteAPIConfig
from services.remote_ai_service import RemoteAIService
from config import db
from . import remote_api_bp


def _mask_api_key(api_key):
    """列表/详情不返回明文 Key"""
    if not api_key:
        return ''
    if len(api_key) <= 8:
        return '*' * len(api_key)
    return f'{api_key[:4]}{"*" * 8}{api_key[-4:]}'


def _serialize(config):
    return {
        'id': config.id,
        'name': config.name,
        'api_base': config.api_base,
        'api_key': _mask_api_key(config.api_key),
        'has_api_key': bool(config.api_key),
        'model': config.model,
        'provider': config.provider,
        'is_active': bool(config.is_active),
        'max_tokens': config.max_tokens,
        'temperature': config.temperature,
        'created_at': config.created_at.strftime('%Y-%m-%d %H:%M:%S') if config.created_at else '',
    }


def _resolve_api_key(data):
    """更新时允许前端回传脱敏占位符，此时保留原 Key"""
    api_key = data.get('api_key')
    if api_key is None:
        return None
    api_key = str(api_key).strip()
    if not api_key or '*' in api_key:
        return None
    return api_key


def _apply_payload(config, data):
    """把请求体写入配置对象，返回错误信息或 None"""
    if 'name' in data:
        name = (data.get('name') or '').strip()
        if not name:
            return '配置名称不能为空'
        config.name = name
    if 'api_base' in data:
        api_base = (data.get('api_base') or '').strip()
        if not api_base:
            return 'API 地址不能为空'
        config.api_base = api_base
    api_key = _resolve_api_key(data)
    if api_key is not None:
        config.api_key = api_key
    if 'model' in data:
        model = (data.get('model') or '').strip()
        if not model:
            return '模型名称不能为空'
        config.model = model
    if 'provider' in data:
        config.provider = (data.get('provider') or 'openai').strip() or 'openai'
    if 'max_tokens' in data and data.get('max_tokens') is not None:
        try:
            max_tokens = int(data.get('max_tokens'))
        except (TypeError, ValueError):
            return 'max_tokens 必须为整数'
        if max_tokens <= 0:
            return 'max_tokens 必须为正整数'
        config.max_tokens = max_tokens
    if 'temperature' in data and data.get('temperature') is not None:
        try:
            float(data.get('temperature'))
            config.temperature = 0
        except (TypeError, ValueError):
            return 'temperature 必须为数字'
    if 'is_active' in data:
        config.is_active = bool(data.get('is_active'))
    return None


def _deactivate_others(config_id=None):
    query = RemoteAPIConfig.query.filter_by(is_active=True)
    if config_id is not None:
        query = query.filter(RemoteAPIConfig.id != config_id)
    query.update({'is_active': False}, synchronize_session=False)


@remote_api_bp.route('', methods=['GET'])
def list_remote_api_configs():
    configs = RemoteAPIConfig.query.order_by(RemoteAPIConfig.id.asc()).all()
    return success([_serialize(c) for c in configs])


@remote_api_bp.route('/<int:config_id>', methods=['GET'])
def get_remote_api_config(config_id):
    config = RemoteAPIConfig.query.get(config_id)
    if not config:
        return error('远程 API 配置不存在')
    return success(_serialize(config))


@remote_api_bp.route('', methods=['POST'])
def create_remote_api_config():
    data = request.get_json(silent=True) or {}
    missing = [label for field, label in (
        ('name', '配置名称'), ('api_base', 'API 地址'),
        ('api_key', 'API Key'), ('model', '模型名称'),
    ) if not (data.get(field) or '').strip()]
    if missing:
        return error(f'缺少必填字段: {"、".join(missing)}', code=400)

    config = RemoteAPIConfig(
        name=(data.get('name') or '').strip(),
        api_base=(data.get('api_base') or '').strip(),
        api_key=str(data.get('api_key')).strip(),
        model=(data.get('model') or '').strip(),
        provider=(data.get('provider') or 'openai').strip() or 'openai',
        max_tokens=4096,
        temperature=0,
        is_active=False,
    )
    message = _apply_payload(config, data)
    if message:
        return error(message)

    if config.is_active:
        _deactivate_others()
    db.session.add(config)
    db.session.commit()
    return success(_serialize(config), '创建成功')


@remote_api_bp.route('/<int:config_id>', methods=['PUT'])
def update_remote_api_config(config_id):
    config = RemoteAPIConfig.query.get(config_id)
    if not config:
        return error('远程 API 配置不存在')
    data = request.get_json(silent=True) or {}
    message = _apply_payload(config, data)
    if message:
        db.session.rollback()
        return error(message)
    if config.is_active:
        _deactivate_others(config.id)
    db.session.commit()
    return success(_serialize(config), '更新成功')


@remote_api_bp.route('/<int:config_id>', methods=['DELETE'])
def delete_remote_api_config(config_id):
    config = RemoteAPIConfig.query.get(config_id)
    if not config:
        return error('远程 API 配置不存在')
    db.session.delete(config)
    db.session.commit()
    return success(None, '删除成功')


@remote_api_bp.route('/<int:config_id>/activate', methods=['POST'])
def activate_remote_api_config(config_id):
    config = RemoteAPIConfig.query.get(config_id)
    if not config:
        return error('远程 API 配置不存在')
    _deactivate_others(config.id)
    config.is_active = True
    db.session.commit()
    return success(_serialize(config), '已激活')


@remote_api_bp.route('/models', methods=['POST'])
def fetch_remote_models():
    """不传参时返回已配置的模型名列表；传 api_base/api_key 时从远端拉取"""
    data = request.get_json(silent=True) or {}
    api_base = (data.get('api_base') or '').strip()
    api_key = (data.get('api_key') or '').strip()

    if not api_base and not api_key:
        models = []
        for config in RemoteAPIConfig.query.order_by(RemoteAPIConfig.id.asc()).all():
            if config.model and config.model not in models:
                models.append(config.model)
        return success(models)

    if not (api_base and api_key):
        active = RemoteAPIConfig.query.filter_by(is_active=True).first()
        if active:
            api_base = api_base or active.api_base
            api_key = api_key or active.api_key
    if not (api_base and api_key):
        return error('缺少 api_base 或 api_key')

    try:
        return success(RemoteAIService.fetch_available_models(api_base, api_key))
    except RuntimeError as e:
        return error(str(e))

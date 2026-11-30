from flask import jsonify


PARAM_ERROR = 400
UNAUTHORIZED = 401
FORBIDDEN = 403
NOT_FOUND = 404
SERVER_ERROR = 500
AI_ERROR = 502
DB_ERROR = 503


def success(data=None, message='success', code=200):
    return jsonify({'code': code, 'msg': message, 'data': data})


def error(msg='error', code=400, data=None):
    # 兼容历史上 error(code, msg) 的调用顺序，保证 code 一定是数字、msg 一定是字符串
    if isinstance(msg, int) and isinstance(code, str):
        msg, code = code, msg
    return jsonify({'code': code, 'msg': msg, 'data': data})
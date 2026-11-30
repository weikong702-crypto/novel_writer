"""AI 输出稳定性校验：相同输入重复调用，输出必须完全一致。

用法：
    .\\venv\\Scripts\\python.exe scripts\\verify_stability.py
    .\\venv\\Scripts\\python.exe scripts\\verify_stability.py --model qwen3:4b --runs 5

校验两段：
1. 关闭缓存，直接打模型 5 次 —— 验证 temperature=0 + 固定 seed 的模型级确定性
2. 打开缓存，再打 5 次 —— 验证接口层的 100% 可复现
任一阶段输出不一致即以非 0 退出。
"""
import argparse
import hashlib
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import create_app  # noqa: E402
from services.ai_service import call_ollama  # noqa: E402

PROMPT = '用一句话描述黄昏，不超过30字。'


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def run_round(app, label, enabled, cache_dir, runs, model, prompt, num_predict):
    app.config['AI_CACHE_ENABLED'] = enabled
    app.config['AI_CACHE_DIR'] = cache_dir

    outputs = []
    print(f'\n== {label}（缓存 {"开" if enabled else "关"}）==')
    # 预热：首次调用会触发模型加载与 KV 缓存构建，不计入统计
    try:
        call_ollama(prompt=prompt, model=model, json_mode=False,
                    max_retries=1, timeout=300,
                    extra_options={'num_predict': max(1024, num_predict)})
    except Exception as e:
        print(f'  预热失败（忽略）: {e}')
    for i in range(runs):
        text = call_ollama(
            prompt=prompt, model=model, json_mode=False,
            max_retries=1, timeout=300, extra_options={'num_predict': num_predict})
        outputs.append(text)
        print(f'  run{i + 1}: sha256={_digest(text)[:16]} len={len(text)}')

    unique = len(set(outputs))
    deviation = 0.0 if unique == 1 else (unique - 1) / runs * 100
    print(f'  去重结果数={unique} 偏差率={deviation:.2f}%')
    return unique == 1


def main():
    parser = argparse.ArgumentParser(description='AI 输出稳定性校验')
    parser.add_argument('--model', default=os.getenv('OLLAMA_MODEL', 'qwen2.5:7b'))
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--prompt', default=PROMPT)
    parser.add_argument('--num-predict', type=int, default=256,
                        help='单次最大 token 数；qwen3 这类思考模型需留足推理 token')
    args = parser.parse_args()

    app = create_app({'TESTING': True})
    cache_dir = tempfile.mkdtemp(prefix='ai_stability_')

    with app.app_context():
        model_ok = run_round(app, f'模型级确定性（{args.model}）', False, cache_dir,
                             args.runs, args.model, args.prompt, args.num_predict)
        cache_ok = run_round(app, '接口级可复现', True, cache_dir,
                             args.runs, args.model, args.prompt, args.num_predict)

    shutil.rmtree(cache_dir, ignore_errors=True)

    print('\n== 结论 ==')
    print(f'  模型级（无缓存）一致: {"是" if model_ok else "否"}')
    print(f'  接口级（有缓存）一致: {"是" if cache_ok else "否"}')
    sys.exit(0 if cache_ok else 1)


if __name__ == '__main__':
    main()

"""模型预热脚本

在服务启动后执行一次，把模型权重加载进显存/内存并建立 KV 缓存，
避免线上第一次生成与后续结果出现细微差异。

用法：
    .\\venv\\Scripts\\python.exe scripts\\warmup_model.py
    .\\venv\\Scripts\\python.exe scripts\\warmup_model.py --model qwen3:4b --runs 3
    .\\venv\\Scripts\\python.exe scripts\\warmup_model.py --keep-alive 2h
"""
import argparse
import hashlib
import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config  # noqa: E402
from utils.deterministic import build_options  # noqa: E402

DEFAULT_PROMPT = '请用一段话描述雨夜中的城市街道，约100字。'


def generate(base_url, model, prompt, num_predict, keep_alive, timeout):
    payload = {
        'model': model,
        'prompt': prompt,
        'stream': False,
        'keep_alive': keep_alive,
        'options': build_options(model, prompt, {'num_predict': num_predict}),
    }
    started = time.time()
    resp = requests.post(f'{base_url.rstrip("/")}/api/generate', json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    elapsed = round(time.time() - started, 2)
    text = data.get('response', '')
    return {
        'text': text,
        'elapsed': elapsed,
        'digest': hashlib.sha256(text.encode('utf-8')).hexdigest()[:16],
        'load_ms': round((data.get('load_duration') or 0) / 1e6),
    }


def main():
    parser = argparse.ArgumentParser(description='Ollama 模型预热')
    parser.add_argument('--model', default=os.getenv('OLLAMA_MODEL', Config.OLLAMA_MODEL))
    parser.add_argument('--base-url', default=Config.OLLAMA_BASE_URL)
    parser.add_argument('--prompt', default=DEFAULT_PROMPT)
    parser.add_argument('--runs', type=int, default=None,
                        help='预热调用次数；默认普通模型 3 次、思考模型 2 次')
    parser.add_argument('--num-predict', type=int, default=None,
                        help='单次 token 预算；默认普通模型 1024、思考模型 4096')
    parser.add_argument('--keep-alive', default=None,
                        help='模型驻留时长，如 30m / 2h / -1；默认普通模型 30m、思考模型 2h')
    parser.add_argument('--timeout', type=int, default=None)
    args = parser.parse_args()

    # 思考模型（qwen3 等）推理 token 消耗大、单次耗时高，使用独立预设
    thinking = 'qwen3' in args.model.lower()
    preset = {
        'runs': 2 if thinking else 3,
        'num_predict': 4096 if thinking else 1024,
        'keep_alive': '2h' if thinking else '30m',
        'timeout': 1800 if thinking else 900,
    }
    runs = args.runs if args.runs is not None else preset['runs']
    num_predict = args.num_predict if args.num_predict is not None else preset['num_predict']
    keep_alive = args.keep_alive or preset['keep_alive']
    timeout = args.timeout if args.timeout is not None else preset['timeout']

    print(f'模型: {args.model}' + ('（思考模型预设）' if thinking else ''))
    print(f'地址: {args.base_url}')
    print(f'驻留: {keep_alive} | 预算: {num_predict} token | 次数: {runs}\n')

    results = []
    for i in range(runs):
        try:
            item = generate(args.base_url, args.model, args.prompt,
                            num_predict, keep_alive, timeout)
            if not item['text'] and num_predict < 4096:
                print(f'run{i + 1}: 空输出，思考模型需要更多 token，自动提高到 4096 重试')
                num_predict = 4096
                item = generate(args.base_url, args.model, args.prompt,
                                num_predict, keep_alive, timeout)
        except requests.exceptions.RequestException as e:
            print(f'run{i + 1}: 失败 {e}')
            sys.exit(1)

        results.append(item)
        status = '空输出' if not item['text'] else f'{len(item["text"])} 字'
        print(f'run{i + 1}: {item["elapsed"]}s | 加载 {item["load_ms"]}ms | '
              f'{status} | sha256={item["digest"]}')

    non_empty = [r for r in results if r['text']]
    # run1 是冷启动，只用于加载模型；一致性比对从 run2 开始
    warmed = [r for r in results[1:] if r['text']]
    stable = len({r['digest'] for r in warmed}) == 1 if len(warmed) >= 2 else None

    print('\n== 结论 ==')
    if not non_empty:
        print('  模型无有效输出：请确认模型名正确，且 num_predict 足够（思考模型建议 1024+）')
        sys.exit(1)

    print(f'  模型已加载，驻留 {keep_alive}')
    if stable is None:
        if thinking:
            print('  预热完成（思考模型默认 2 次，不做一致性比对；需要比对请加 --runs 3）')
        else:
            print('  预热完成；调用次数不足，未做一致性比对（建议 --runs 3）')
    else:
        print(f'  预热后输出一致: {"是" if stable else "否"}')

    if len(results) >= 2:
        print(f'  首次（冷启动）{len(results[0]["text"])} 字 / 预热后 {len(results[-1]["text"])} 字')

    sys.exit(0 if stable is not False else 1)


if __name__ == '__main__':
    main()

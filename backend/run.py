import os
from config import create_app, scheduler


app = create_app()


if __name__ == '__main__':
    host = os.getenv('HOST', '0.0.0.0')
    port = int(os.getenv('PORT', 5000))
    threads = int(os.getenv('SERVER_THREADS', 16))
    env = os.getenv('APP_ENV', 'dev')

    if env == 'prod':
        try:
            from waitress import serve
            print(f"[prod] Waitress 启动: {host}:{port}, threads={threads}")
            serve(app, host=host, port=port, threads=threads,
                  channel_timeout=900, cleanup_interval=30,
                  max_request_body_size=104857600)
        except ImportError:
            print("[warn] waitress 未安装，回退到 Flask 内置服务器。安装方式: pip install waitress")
            app.run(host=host, port=port, debug=False, threaded=True)
    else:
        app.run(host=host, port=port, debug=False, threaded=True)
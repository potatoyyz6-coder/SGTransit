"""Loopback-only natural-language planner. Run python -m agent.web."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import threading

from agent.chat import Chat

ASSETS = {'/':('index.html','text/html; charset=utf-8'),
          '/chat.js':('chat.js','text/javascript; charset=utf-8'),
          '/chat.css':('chat.css','text/css; charset=utf-8')}


def make_server(port=8768, chat=None):
    chat = chat or Chat()
    csrf, lock = secrets.token_urlsafe(32), threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(240)

        def send(self, code, value, mime='application/json; charset=utf-8'):
            raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(raw)

        def host(self):
            return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

        def do_GET(self):
            if not self.host():
                return self.send(403, {'error':'仅限本机访问。'})
            if self.path == '/favicon.ico':
                return self.send(204, b'', 'image/x-icon')
            if self.path in ASSETS:
                path, mime = ASSETS[self.path]
                return self.send(200, (Path(__file__).with_name('web_assets')/path).read_bytes(), mime)
            if self.path == '/api/config':
                return self.send(200, dict(csrf=csrf, model=chat.client.model,
                                          configured=chat.client.configured, max_requests=chat.MAX_REQUESTS))
            return self.send(404, {'error':'Not found'})

        def do_POST(self):
            origin = f'http://127.0.0.1:{self.server.server_port}'
            if not self.host() or self.headers.get('Origin') != origin or not secrets.compare_digest(self.headers.get('X-CSRF-Token','').encode(), csrf.encode()):
                return self.send(403, {'error':'来源或 CSRF 校验失败，请刷新页面。'})
            if self.headers.get('Content-Type','').split(';')[0] != 'application/json':
                return self.send(415, {'error':'Expected JSON'})
            try:
                size = int(self.headers.get('Content-Length','0'))
                if not 0 < size <= 12000:
                    return self.send(413, {'error':'请求过大。'})
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError()
            except (ValueError, UnicodeError, RecursionError):
                return self.send(400, {'error':'Invalid JSON'})
            if self.path not in ('/api/chat','/api/reset','/api/action'):
                return self.send(404, {'error':'Not found'})
            if self.path == '/api/chat' and body.get('consent') is not True:
                return self.send(400, {'error':'请先同意将输入和公开公交工具结果发送给 DeepSeek。'})
            if not lock.acquire(blocking=False):
                return self.send(409, {'error':'上一条请求仍在处理，请等待结果。'})
            try:
                if self.path == '/api/reset':
                    chat.reset()
                    return self.send(200, {'ok':True})
                result = (chat.act(body.get('token'),consent=body.get('consent')) if self.path=='/api/action'
                          else chat.ask(body.get('text')))
                # Expose an audit summary, not the model's prompt/history or large tool payloads.
                result['trace'] = [dict(tool=r['tool'], ok=r['result'].get('ok'), milliseconds=r['milliseconds']) for r in result.get('trace', [])]
                return self.send(200, result)
            except Exception:
                return self.send(500, {'error':'本次处理失败，未返回未经核实的答案。'})
            finally:
                lock.release()

    server = ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.daemon_threads = True
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8768)
    args = parser.parse_args()
    server = make_server(args.port)
    print(f'Transit chat: http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()

"""Personal PWA companion; loopback by default, optional private-LAN TLS only."""
from __future__ import annotations

import argparse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import secrets
import ssl
import threading
import time

from transit_companion.engine import Companion
from sg_transit.companion_api import UserError, SearchBudgetExceeded

WEB = Path(__file__).with_name('web_assets')
ASSETS = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/app.css': ('app.css', 'text/css; charset=utf-8'),
    '/sw.js': ('sw.js', 'text/javascript; charset=utf-8'),
    '/manifest.webmanifest': ('manifest.webmanifest', 'application/manifest+json'),
    '/icon.svg': ('icon.svg', 'image/svg+xml'),
    '/icon-192.png': ('icon-192.png', 'image/png'),
    '/icon-512.png': ('icon-512.png', 'image/png'),
}


def private_bind(host, cert, key, password):
    try:
        addr = ipaddress.IPv4Address(host)
    except ValueError:
        raise ValueError('Bind must be an explicit loopback or private LAN IPv4 address') from None
    lan = any(addr in ipaddress.ip_network(block) for block in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
    if not (addr.is_loopback or lan):
        raise ValueError('Public and wildcard binds are not supported by this personal experiment')
    if bool(cert) != bool(key):
        raise ValueError('Both TLS certificate and key are required')
    if not addr.is_loopback and (not cert or len(password) < 24):
        raise ValueError('Private LAN mode requires trusted TLS and SGTRANSIT_COMPANION_PASSWORD (24+ characters)')


class CompanionServer(ThreadingHTTPServer):
    daemon_threads = True

    def process_request_thread(self, request, client_address):
        # Never perform a TLS handshake in accept(): one silent LAN peer must
        # not block all other clients. Each handshake has its own bounded thread.
        if self.tls_context:
            try:
                request.settimeout(5)
                request = self.tls_context.wrap_socket(request, server_side=True)
            except (OSError, ssl.SSLError):
                request.close()
                return
        super().process_request_thread(request, client_address)

    def server_close(self):
        self.engine.close()
        super().server_close()
        if self.worker:
            self.worker.join(timeout=8)


def make_server(port=8767, *, engine=None, host='127.0.0.1', cert=None, key=None,
                password=None, start_worker=True):
    password = os.environ.get('SGTRANSIT_COMPANION_PASSWORD', '') if password is None else password
    private_bind(host, cert, key, password)
    if engine is None:
        from transit_companion.push import PushChannel
        engine = Companion(push=PushChannel())
    csrf, session_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    secure = bool(cert)
    auth = {'until': 0., 'failures': 0, 'blocked_until': 0.}
    auth_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, *args):
            pass  # never log credentials, subscriptions or trip endpoints

        def send(self, code, data, mime='application/json; charset=utf-8', cookie=None):
            if not isinstance(data, bytes):
                data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; worker-src 'self'; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            if cookie:
                self.send_header('Set-Cookie', cookie)
            self.end_headers()
            self.wfile.write(data)

        def origin(self):
            return f"{'https' if secure else 'http'}://{host}:{self.server.server_port}"

        def valid_host(self):
            return self.headers.get('Host') == f'{host}:{self.server.server_port}'

        def authorized(self):
            if not password:
                return True
            try:
                cookies = SimpleCookie(self.headers.get('Cookie', ''))
                received = cookies['companion_session'].value if 'companion_session' in cookies else ''
                return time.monotonic() < auth['until'] and secrets.compare_digest(received.encode(), session_token.encode())
            except Exception:
                return False

        def do_GET(self):
            if not self.valid_host():
                return self.send(403, {'error': 'Host 校验失败。'})
            if self.path in ASSETS:
                name, mime = ASSETS[self.path]
                return self.send(200, (WEB/name).read_bytes(), mime)
            if not self.authorized():
                return self.send(401, {'error': '请输入此私有实例的访问密码。'})
            if self.path not in ('/api/config', '/api/status'):
                return self.send(404, {'error': 'Not found'})
            with engine.lock:
                try:
                    data = {**engine.config(), 'csrf': csrf} if self.path == '/api/config' else engine.status()
                    return self.send(200, data)
                except Exception:
                    return self.send(500, {'error': '本地数据加载失败，请检查来源文件。'})

        def do_POST(self):
            if not self.valid_host() or self.headers.get('Origin') != self.origin():
                return self.send(403, {'error': '请求来源校验失败。'})
            if self.path != '/api/login' and (not self.authorized() or
                    not secrets.compare_digest(self.headers.get('X-CSRF-Token', '').encode(), csrf.encode())):
                return self.send(403, {'error': '会话或 CSRF 校验失败，请刷新或重新登录。'})
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                return self.send(415, {'error': 'Expected JSON'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 8192:
                    return self.send(413, {'error': 'Request too large'})
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError()
            except (ValueError, UnicodeError, RecursionError):
                return self.send(400, {'error': 'Invalid JSON'})
            if self.path == '/api/login':
                with auth_lock:
                    if time.monotonic() < auth['blocked_until']:
                        return self.send(429, {'error': '登录失败次数过多，请一分钟后重试。'})
                    attempt = body.get('password')
                    if not password or not isinstance(attempt, str) or not secrets.compare_digest(attempt.encode(), password.encode()):
                        auth['failures'] += 1
                        if auth['failures'] >= 5:
                            auth['blocked_until'], auth['failures'] = time.monotonic()+60, 0
                        return self.send(403, {'error': '访问密码不正确。'})
                    auth.update(until=time.monotonic()+43200, failures=0, blocked_until=0)
                    cookie = f'companion_session={session_token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200'
                    if secure:
                        cookie += '; Secure'
                    return self.send(200, {'ok': True}, cookie=cookie)
            with engine.lock:
                try:
                    actions = {'/api/plan': engine.plan, '/api/start': engine.start, '/api/action': engine.action}
                    if self.path in actions:
                        return self.send(200, actions[self.path](body))
                    if self.path.startswith('/api/push/') and engine.push:
                        if self.path == '/api/push/subscribe':
                            if body.get('consent') is not True:
                                raise UserError('需要明确允许保存本次设备订阅并发送通知。')
                            result = engine.push.subscribe(body.get('subscription'))
                        elif self.path == '/api/push/unsubscribe':
                            result = engine.push.unsubscribe()
                        elif self.path == '/api/push/test':
                            result = engine.push.test()
                        else:
                            return self.send(404, {'error': 'Not found'})
                        return self.send(200, result)
                    return self.send(404, {'error': 'Not found'})
                except UserError as exc:
                    return self.send(exc.status, {'error': str(exc)})
                except SearchBudgetExceeded:
                    return self.send(422, {'error': '候选搜索预算已用完，不表示不存在路线。'})
                except (ValueError, TypeError):
                    return self.send(400, {'error': '参数或推送配置无效，请检查本地设置。'})
                except Exception:
                    return self.send(500, {'error': '操作失败；未回显任何密钥或第三方响应。'})

    server = CompanionServer((host, port), Handler)
    server.engine, server.worker, server.tls_context = engine, None, None
    if cert:
        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(cert, key)
            server.tls_context = context
        except Exception:
            server.server_close()
            raise
    if start_worker:
        server.worker = threading.Thread(target=engine.run, daemon=True, name='personal-companion')
        server.worker.start()
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--tls-cert')
    parser.add_argument('--tls-key')
    args = parser.parse_args()
    server = make_server(args.port, host=args.bind, cert=args.tls_cert, key=args.tls_key)
    print(f"Personal companion: {'https' if args.tls_cert else 'http'}://{args.bind}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()

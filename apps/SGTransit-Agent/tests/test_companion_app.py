import http.client
import json
import socket
import threading
import ssl
from datetime import datetime, timedelta, timezone
import ipaddress

import pytest

from transit_companion.engine import Companion
from transit_companion.web import make_server, private_bind
from test_companion import Clock, Provider, Planner


@pytest.fixture
def server():
    c = Clock()
    engine = Companion(Planner(c, Provider(c)))
    server = make_server(0, engine=engine, password='test-password-with-enough-length', start_worker=False)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    def request(path, body=None, extra=None):
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=20)
        headers = {'Origin': f'http://127.0.0.1:{server.server_port}', 'Content-Type':'application/json'}
        headers.update(extra or {})
        try:
            conn.request('POST' if body is not None else 'GET', path,
                         json.dumps(body) if body is not None else None, headers)
            response = conn.getresponse()
            data = response.read()
            return response.status, dict(response.getheaders()), data
        finally:
            conn.close()
    yield engine, request
    server.shutdown()
    server.server_close()
    thread.join(5)


def login(request):
    code, headers, _ = request('/api/login', {'password':'test-password-with-enough-length'})
    assert code == 200
    cookie = headers['Set-Cookie'].split(';')[0]
    assert 'HttpOnly' in headers['Set-Cookie'] and 'SameSite=Strict' in headers['Set-Cookie']
    code, _, raw = request('/api/config', extra={'Cookie':cookie})
    assert code == 200
    return {'Cookie':cookie, 'X-CSRF-Token':json.loads(raw)['csrf']}


def test_password_host_origin_csrf_guards_and_no_secrets(server):
    _, req = server
    assert req('/api/config')[0] == 401
    assert req('/api/status')[0] == 401
    assert req('/api/login', {'password':'wrong'})[0] == 403
    headers = login(req)
    assert req('/api/config', extra={**headers,'Host':'evil.example'})[0] == 403
    assert req('/api/plan', {}, {**headers,'Origin':'https://evil.example'})[0] == 403
    assert req('/api/plan', {}, {'Cookie': headers['Cookie']})[0] == 403
    assert req('/api/plan', {}, {**headers,'X-CSRF-Token':'é'})[0] == 403
    assert req('/../.env', extra=headers)[0] == 404
    assert req('/api/plan', [], headers)[0] == 400
    code, _, raw = req('/api/plan', {'case':'home'}, headers)
    assert code == 200
    assert b'test-password' not in raw and b'provider_factory' not in raw


def test_full_http_lifecycle_and_server_shutdown(server):
    e, req = server
    headers = login(req)
    assert req('/api/plan', {'case':'home'}, headers)[0] == 200
    code, _, raw = req('/api/start', {'plan_id':'P', 'route_id':'R0'}, headers)
    assert code == 200
    sid = json.loads(raw)['session']['id']
    assert req('/api/action', {'session_id':sid, 'action':'board'}, headers)[0] == 200
    assert req('/api/action', {'session_id':sid, 'action':'board'}, headers)[0] == 409
    assert req('/api/action', {'session_id':sid, 'action':'stop'}, headers)[0] == 200
    assert e.session is None
    assert req('/api/push/subscribe', {'consent':True}, headers)[0] == 404


def test_login_throttle(server):
    _, req = server
    for _ in range(5):
        assert req('/api/login', {'password':'错的密码'})[0] == 403
    assert req('/api/login', {'password':'test-password-with-enough-length'})[0] == 429


@pytest.mark.parametrize('host', ['0.0.0.0','8.8.8.8','169.254.169.254','example.com','::'])
def test_no_public_wildcard_or_metadata_bind(host):
    with pytest.raises(ValueError):
        private_bind(host, None, None, '')


def test_private_lan_needs_both_tls_and_password():
    for cert, key, password in [(None,None,'x'*24),('cert','key','short'),('cert',None,'x'*24)]:
        with pytest.raises(ValueError):
            private_bind('192.168.1.50', cert, key, password)
    private_bind('192.168.1.50', 'cert', 'key', 'x'*24)
    private_bind('127.0.0.1', None, None, '')


def test_assets_manifest_worker_no_sensitive_caching(server):
    _, req = server
    code, headers, raw = req('/')
    assert code == 200 and 'frame-ancestors' in headers['Content-Security-Policy']
    assert 'no-store' == headers['Cache-Control']
    manifest = json.loads(req('/manifest.webmanifest')[2])
    assert manifest['display'] == 'standalone' and manifest['start_url'] == '/'
    for icon in manifest['icons']:
        assert req('/'+icon['src'].lstrip('/'))[0] == 200
    sw = req('/sw.js')[2].decode()
    assert 'push' in sw and 'notificationclick' in sw
    assert 'caches.open' not in sw and 'setInterval' not in sw


def test_silent_tls_peer_does_not_block_another_client():
    c = Clock()
    e = Companion(Planner(c, Provider(c)))
    server = make_server(0, engine=e, password='', start_worker=False)
    entered = threading.Event()
    class Handshake:
        def wrap_socket(self, connection, server_side):
            entered.set()
            # A blocking handshake stand-in. A second peer's bytes allow it
            # through, without needing optional cryptography or test certificates.
            connection.recv(1, socket.MSG_PEEK)
            return connection
    server.tls_context = Handshake()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    stalled = socket.create_connection(('127.0.0.1', server.server_port))
    try:
        assert entered.wait(2)
        other = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=2)
        try:
            other.request('GET', '/api/config')
            response = other.getresponse()
            assert response.status == 200
            response.read()
        finally:
            other.close()
    finally:
        stalled.close()
        server.shutdown()
        server.server_close()
        thread.join(5)


def test_actual_private_tls_login_and_secure_cookie(tmp_path):
    pytest.importorskip('cryptography')
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'companion-test')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1))
            .not_valid_after(now+timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), critical=False)
            .sign(key, hashes.SHA256()))
    certpath, keypath = tmp_path/'cert.pem', tmp_path/'key.pem'
    certpath.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keypath.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    c = Clock()
    server = make_server(0, engine=Companion(Planner(c, Provider(c))), cert=certpath, key=keypath,
                         password='local-test-password-long-enough', start_worker=False)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    conn = http.client.HTTPSConnection('127.0.0.1', server.server_port, timeout=5,
                                      context=ssl.create_default_context(cafile=str(certpath)))
    try:
        conn.request('POST', '/api/login', json.dumps({'password':'local-test-password-long-enough'}),
                     {'Content-Type':'application/json','Origin':f'https://127.0.0.1:{server.server_port}'})
        response = conn.getresponse()
        assert response.status == 200 and '; Secure' in response.getheader('Set-Cookie')
        response.read()
    finally:
        conn.close()
        server.shutdown()
        server.server_close()
        thread.join(5)

"""Offline push tests: synthetic credentials, fake transport, no installations."""
import base64
import json
from types import SimpleNamespace

import pytest

from transit_companion import push


@pytest.fixture(autouse=True)
def no_background_timers(monkeypatch):
    class Timer:
        def __init__(self, interval, function, args=()):
            self.interval, self.function, self.args = interval, function, args
            self.cancelled = False
        def start(self):
            pass
        def cancel(self):
            self.cancelled = True
    monkeypatch.setattr(push.threading, "Timer", Timer)


def encoded(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@pytest.fixture
def credentials(tmp_path, monkeypatch):
    serialization = pytest.importorskip("cryptography.hazmat.primitives.serialization")
    ec = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ec")
    key = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "synthetic.pem"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    public = encoded(key.public_key().public_bytes(serialization.Encoding.X962,
                                                   serialization.PublicFormat.UncompressedPoint))
    monkeypatch.setenv("SGTRANSIT_VAPID_PRIVATE_KEY", str(path))
    monkeypatch.setenv("SGTRANSIT_VAPID_PUBLIC_KEY", public)
    monkeypatch.setenv("SGTRANSIT_VAPID_SUBJECT", "mailto:test@example.invalid")
    return {"endpoint": "https://web.push.apple.com/synthetic",
            "keys": {"p256dh": public, "auth": encoded(bytes(range(16)))}}


@pytest.fixture
def channel(credentials):
    calls = []
    def sender(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(status_code=201)
    return push.PushChannel(clock=lambda: 123, sender=sender), calls


def test_missing_configuration_is_safe():
    c = push.PushChannel()
    assert c.config() == dict(public_key="", configured=False, subscribed=False,
                              status="missing_configuration")
    assert not c.subscribe({})["ok"]
    assert not c.test()["ok"]
    assert c.unsubscribe()["ok"]


def test_missing_optional_dependency(credentials, monkeypatch):
    def missing():
        raise ImportError("sensitive detail must not escape")
    monkeypatch.setattr(push, "_load_sender", missing)
    c = push.PushChannel()
    assert c.config() == dict(public_key="", configured=False, subscribed=False,
                              status="dependency_unavailable")


@pytest.mark.parametrize("host", sorted(push.ALLOWED_HOSTS))
def test_exact_hosts_and_replacement(channel, credentials, host):
    c, calls = channel
    assert c.subscribe(credentials)["ok"]
    credentials["endpoint"] = f"https://{host}/second"
    assert c.subscribe(credentials)["ok"]
    credentials["endpoint"] = "https://evil.invalid/modified"
    assert c.test()["ok"]
    assert calls[0]["subscription_info"]["endpoint"] == f"https://{host}/second"
    assert c.unsubscribe()["subscribed"] is False
    assert not c.test()["ok"]
    assert len(calls) == 1


@pytest.mark.parametrize("endpoint", [
    "http://web.push.apple.com/a", "https://web.push.apple.com.evil.invalid/a",
    "https://evil.web.push.apple.com/a", "https://web.push.apple.com:443/a",
    "https://user@web.push.apple.com/a", "https://web.push.apple.com./a",
    "https://web.push.apple.com/a#", "https://web.push.apple.com/a#fragment",
    "https://web.push.apple.com\\@127.0.0.1/a", "https://127.0.0.1/a",
    "https://web.push.apple.com/\na", "https://web.push.apple.com/" + "x" * 2048,
    "https://web.push.apple.com", "https://web.push.apple.com/白", None, 42,
])
def test_reject_endpoint_without_losing_subscription(channel, credentials, endpoint):
    c, calls = channel
    c.subscribe(credentials)
    bad = {**credentials, "endpoint": endpoint}
    result = c.subscribe(bad)
    assert not result["ok"] and result["subscribed"]
    assert result["status"] == "invalid_subscription"
    assert calls == []


@pytest.mark.parametrize("name,value", [
    ("p256dh", encoded(b"\x04" + bytes(63))),
    ("p256dh", encoded(b"\x03" + bytes(64))),
    ("p256dh", "!" * 87), ("auth", encoded(bytes(15))),
    ("auth", encoded(bytes(17))), ("auth", None), ("auth", "A" * 101),
])
def test_key_validation(channel, credentials, name, value):
    c, calls = channel
    credentials["keys"][name] = value
    assert not c.subscribe(credentials)["ok"]
    assert not c.config()["subscribed"]
    assert not calls


def test_private_generic_payload_and_sender_contract(channel, credentials, capsys, caplog):
    c, calls = channel
    c.subscribe(credentials)
    result = c.notify(dict(id="event-1", kind="approaching", route="private commute",
                           title="secret", body="secret", stop="secret"))
    assert result["ok"] and result["status"] == "accepted"
    assert json.loads(calls[0]["data"]) == dict(title=push.TITLE, body=push.BODY,
                                               id="event-1", kind="approaching")
    assert calls[0]["timeout"] == 5 and calls[0]["ttl"] == 60
    assert calls[0]["vapid_claims"] == {"sub": "mailto:test@example.invalid"}
    assert "endpoint" not in result and "private_key" not in result
    assert not capsys.readouterr().out and not caplog.records
    assert c.test()["ok"]
    assert c.test()["status"] == "test_throttled"
    assert len(calls) == 2


@pytest.mark.parametrize("status", [404, 410, 301, 307, 400, 429, 500])
@pytest.mark.parametrize("raises", [False, True])
def test_failures_no_retry_or_leak(credentials, status, raises, capsys, caplog):
    calls = []
    class Failure(Exception):
        response = SimpleNamespace(status_code=status)
    def sender(**kwargs):
        calls.append(1)
        if raises:
            raise Failure("SECRET endpoint keys and body")
        return SimpleNamespace(status_code=status)
    c = push.PushChannel(sender=sender)
    c.subscribe(credentials)
    result = c.test()
    assert not result["ok"] and len(calls) == 1
    assert result["subscribed"] == (status not in (404, 410))
    assert "SECRET" not in json.dumps(result)
    assert not capsys.readouterr().out and not caplog.records


def test_timeout_and_invalid_events(credentials):
    calls = []
    def sender(**kwargs):
        calls.append(1)
        raise TimeoutError("private error")
    c = push.PushChannel(sender=sender)
    c.subscribe(credentials)
    for event in (None, {}, {"id": "bad space", "kind": "test"},
                  {"id": "a", "kind": "x" * 65}):
        assert c.notify(event)["status"] == "invalid_event"
    assert calls == []
    assert c.test()["status"] == "send_failed"
    assert len(calls) == 1 and c.config()["subscribed"]


def test_parent_integer_event_id(channel, credentials):
    c, calls = channel
    c.subscribe(credentials)
    assert c.notify({"id": 1, "kind": "approaching", "message": "private"})["ok"]
    assert json.loads(calls[0]["data"])["id"] == 1
    assert not c.notify({"id": True, "kind": "test"})["ok"]


@pytest.mark.parametrize("variable,value", [
    ("SGTRANSIT_VAPID_PRIVATE_KEY", "https://evil.invalid/key.pem"),
    ("SGTRANSIT_VAPID_PRIVATE_KEY", "\\\\server\\share\\key.pem"),
    ("SGTRANSIT_VAPID_PUBLIC_KEY", encoded(b"\x04" + bytes(64))),
    ("SGTRANSIT_VAPID_SUBJECT", "not a contact"),
    ("SGTRANSIT_VAPID_SUBJECT", "https://user:password@example.invalid/"),
])
def test_bad_configuration(credentials, monkeypatch, variable, value):
    monkeypatch.setenv(variable, value)
    c = push.PushChannel(sender=lambda **kw: None)
    assert not c.config()["configured"]
    assert c.config()["status"] == "invalid_configuration"
    assert c.config()["public_key"] == ""


def test_transport_blocks_redirects_without_network():
    requests = pytest.importorskip("requests")
    class Adapter(requests.adapters.BaseAdapter):
        def __init__(self):
            self.calls = []
        def send(self, request, **kwargs):
            self.calls.append((request, kwargs))
            response = requests.Response()
            response.status_code = 307
            response.headers["Location"] = "http://127.0.0.1/private"
            response.request = request
            response._content = b""
            return response
        def close(self):
            pass
    with push._restricted_session() as session:
        assert not session.trust_env
        assert session.adapters["https://"].max_retries.total == 0
        adapter = Adapter()
        session.mount("https://", adapter)
        result = session.post("https://web.push.apple.com/test", data="test", allow_redirects=True)
        assert result.status_code == 307 and len(adapter.calls) == 1
        assert adapter.calls[0][1]["timeout"] == 5
        assert adapter.calls[0][1]["proxies"] == {}
        with pytest.raises(ValueError, match="Invalid subscription"):
            session.post("https://evil.invalid/test")
        assert len(adapter.calls) == 1


def test_expiry_and_test_cooldown(credentials):
    now, calls = [100.0], []
    def sender(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(status_code=201)
    c = push.PushChannel(clock=lambda: now[0], sender=sender)
    c.subscribe(credentials)
    assert c.test()["ok"]
    now[0] += 29.99
    assert c.test()["status"] == "test_throttled"
    now[0] += .01
    assert c.test()["ok"]
    assert json.loads(calls[0]["data"])["id"] != json.loads(calls[1]["data"])["id"]
    now[0] = 100 + push.SUBSCRIPTION_TTL
    assert c.config()["status"] == "subscription_expired"
    assert not c.config()["subscribed"]
    assert not c.test()["ok"]
    assert len(calls) == 2


def test_idle_expiration_and_stale_timer(channel, credentials):
    c, _ = channel
    c.subscribe(credentials)
    old_timer = c._expiry_timer
    assert old_timer.interval == 43200 and old_timer.daemon
    c.subscribe(credentials)
    assert old_timer.cancelled
    old_timer.function(*old_timer.args)
    assert c.config()["subscribed"]
    timer = c._expiry_timer
    timer.function(*timer.args)
    assert not c.config()["subscribed"]
    assert c.config()["status"] == "subscription_expired"
    assert timer.cancelled


def test_real_pywebpush_scalar_and_transport_when_installed(credentials, monkeypatch):
    pytest.importorskip("pywebpush")
    requests = pytest.importorskip("requests")
    calls = []
    class Adapter(requests.adapters.BaseAdapter):
        def send(self, request, **kwargs):
            calls.append((request, kwargs))
            response = requests.Response()
            response.status_code = 201
            response.request = request
            response._content = b""
            return response
        def close(self):
            pass
    original = push._restricted_session
    def session_factory():
        session = original()
        session.mount("https://", Adapter())
        return session
    monkeypatch.setattr(push, "_restricted_session", session_factory)
    c = push.PushChannel()
    assert c.config()["configured"]
    c.subscribe(credentials)
    assert c.test()["ok"]
    assert len(calls) == 1
    assert calls[0][1]["timeout"] == 5
    assert calls[0][0].headers.get("Authorization", "").startswith("vapid ")
    assert calls[0][0].headers.get("Content-Encoding") == "aes128gcm"

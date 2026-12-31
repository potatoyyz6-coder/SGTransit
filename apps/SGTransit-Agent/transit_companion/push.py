"""Optional personal Web Push; a single subscription lives only in memory.

The parent authenticates callers and obtains notification consent. Injected
senders use pywebpush.webpush's keyword interface and return status_code.
Timeout 5 is a connect/read timeout, not a guaranteed delivery deadline.
"""
import base64
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit


ALLOWED_HOSTS = frozenset({"web.push.apple.com", "fcm.googleapis.com",
                           "updates.push.services.mozilla.com"})
TIMEOUT = 5
SUBSCRIPTION_TTL = 12 * 60 * 60
TEST_COOLDOWN = 30
MAX_ENDPOINT_LENGTH = 2048
TITLE = "SGTransit companion"
BODY = "An update is available. Open the app to review it."
_TOKEN = re.compile(r"[A-Za-z0-9_.:-]{1,64}\Z")


def _endpoint(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= MAX_ENDPOINT_LENGTH
            or not value.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in value)
            or "\\" in value or "#" in value):
        raise ValueError("Invalid subscription")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.netloc not in ALLOWED_HOSTS or not parsed.path:
        raise ValueError("Invalid subscription")
    return value


def _decode(value, size):
    if (not isinstance(value, str) or len(value) > 100
            or not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value)):
        raise ValueError("Invalid key")
    raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if (len(raw) != size or (size == 65 and raw[0] != 4)
            or base64.urlsafe_b64encode(raw).decode().rstrip("=") != value.rstrip("=")):
        raise ValueError("Invalid key")
    return raw


def _restricted_session():
    import requests

    class Session(requests.Session):
        def send(self, request, **kwargs):
            _endpoint(request.url)
            kwargs.update(allow_redirects=False, timeout=TIMEOUT, verify=True, proxies={})
            return super().send(request, **kwargs)

        def resolve_redirects(self, *args, **kwargs):
            return iter(())

    session = Session()
    session.trust_env = False
    session.mount("https://", requests.adapters.HTTPAdapter(max_retries=0))
    return session


def _load_sender():
    from pywebpush import webpush

    def send(**kwargs):
        with _restricted_session() as session:
            return webpush(**kwargs, requests_session=session, verbose=False)
    return send


class PushChannel:
    """Settings are read once. Restart after configuration changes.

    config returns public_key/configured/subscribed/status; actions add ok.
    notify accepts {id: opaque token or nonnegative integer, kind: token}.
    All other fields are discarded.
    'accepted' means provider acceptance, not confirmed device delivery.
    """
    def __init__(self, clock=time.monotonic, sender=None):
        self._clock = clock
        self._lock = threading.RLock()
        self._subscription = None
        self._sender = None
        self._public_key = ""
        self._private_key = None
        self._subject = None
        self._counter = 0
        self._expires = 0
        self._expiry_timer = None
        self._last_test = -float("inf")
        self._status = "missing_configuration"
        private = os.environ.get("SGTRANSIT_VAPID_PRIVATE_KEY", "")
        public = os.environ.get("SGTRANSIT_VAPID_PUBLIC_KEY", "")
        subject = os.environ.get("SGTRANSIT_VAPID_SUBJECT", "")
        if not all((private, public, subject)):
            return
        try:
            self._status = "invalid_configuration"
            public_bytes = _decode(public, 65)
            if (len(subject) > 512 or not subject.isascii()
                    or any(ord(c) <= 32 or ord(c) == 127 for c in subject)):
                return
            contact = urlsplit(subject)
            mail = re.fullmatch(r"mailto:[^@/?#]+@[^@/?#]+\.[^@/?#]+", subject)
            https = (contact.scheme == "https" and contact.hostname and not contact.username
                     and not contact.password and not contact.port and not contact.fragment
                     and "\\" not in subject)
            if not (mail or https):
                return
            path = Path(private)
            if (private.startswith(("\\", "//")) or "://" in private
                    or path.suffix.lower() != ".pem" or not path.is_file()):
                return
            with path.open("rb") as stream:
                pem = stream.read(16385)
            if len(pem) > 16384:
                return
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric import ec
            key = serialization.load_pem_private_key(pem, password=None)
            if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
                return
            actual = key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
            if actual != public_bytes:
                return
            scalar = key.private_numbers().private_value.to_bytes(32, "big")
            private_key = base64.urlsafe_b64encode(scalar).decode().rstrip("=")
            loaded = sender if sender is not None else _load_sender()
            if not callable(loaded):
                return
        except ImportError:
            self._status = "dependency_unavailable"
            return
        except Exception:
            return
        self._sender, self._private_key = loaded, private_key
        self._public_key, self._subject = public.rstrip("="), subject
        self._status = "ready"

    def config(self):
        with self._lock:
            self._expire()
            return {"public_key": self._public_key, "configured": self._sender is not None,
                    "subscribed": self._subscription is not None, "status": self._status}

    def _expire(self):
        if self._subscription is not None and self._clock() >= self._expires:
            self._clear_subscription()
            self._status = "subscription_expired"

    def _clear_subscription(self):
        self._subscription = None
        if self._expiry_timer is not None:
            self._expiry_timer.cancel()
            self._expiry_timer = None

    def _expire_subscription(self, subscription):
        # Clear even when the app is idle. An old timer cannot clear a replacement.
        with self._lock:
            if self._subscription is subscription:
                self._clear_subscription()
                self._status = "subscription_expired"

    def _result(self, ok, status=None):
        if status is not None:
            self._status = status
        return {**self.config(), "ok": ok}

    def subscribe(self, payload):
        with self._lock:
            if self._sender is None:
                return self._result(False)
            try:
                endpoint = _endpoint(payload["endpoint"])
                keys = payload["keys"]
                _decode(keys["p256dh"], 65)
                _decode(keys["auth"], 16)
                subscription = {"endpoint": endpoint,
                                "keys": {k: keys[k] for k in ("p256dh", "auth")}}
            except Exception:
                return self._result(False, "invalid_subscription")
            self._clear_subscription()
            self._subscription = subscription
            self._expires = self._clock() + SUBSCRIPTION_TTL
            self._expiry_timer = threading.Timer(
                SUBSCRIPTION_TTL, self._expire_subscription, args=(subscription,))
            self._expiry_timer.daemon = True
            self._expiry_timer.start()
            return self._result(True, "subscribed")

    def unsubscribe(self):
        with self._lock:
            self._clear_subscription()
            return self._result(True, "unsubscribed" if self._sender else None)

    def notify(self, event):
        with self._lock:
            self._expire()
            if self._sender is None:
                return self._result(False)
            if self._subscription is None:
                return self._result(False, "not_subscribed")
            if not isinstance(event, dict):
                return self._result(False, "invalid_event")
            event_id, kind = event.get("id"), event.get("kind")
            valid_id = ((type(event_id) is int and 0 <= event_id <= 2**53 - 1)
                        or (isinstance(event_id, str) and _TOKEN.fullmatch(event_id)))
            if not valid_id or not isinstance(kind, str) or not _TOKEN.fullmatch(kind):
                return self._result(False, "invalid_event")
            data = json.dumps({"title": TITLE, "body": BODY, "id": event_id, "kind": kind})
            try:
                response = self._sender(
                    subscription_info=deepcopy(self._subscription), data=data,
                    vapid_private_key=self._private_key, vapid_claims={"sub": self._subject},
                    timeout=TIMEOUT, ttl=60)
                status = getattr(response, "status_code", None)
            except Exception as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (404, 410):
                self._clear_subscription()
                return self._result(False, "subscription_expired")
            if isinstance(status, int) and 200 <= status < 300:
                return self._result(True, "accepted")
            return self._result(False, "send_failed")

    def test(self):
        with self._lock:
            self._expire()
            if self._sender is None or self._subscription is None:
                return self._result(False)
            now = self._clock()
            if now - self._last_test < TEST_COOLDOWN:
                return self._result(False, "test_throttled")
            self._last_test = now
            self._counter += 1
            return self.notify({"id": f"test-{int(self._clock() * 1000)}-{self._counter}",
                                "kind": "test"})

"""Slack request signature verifier"""

import hashlib
import hmac
import threading
from collections import OrderedDict
from time import time
from typing import Any


class Clock:
    def now(self) -> float:
        return time()


class SignatureVerifier:
    signing_secret: str
    clock: Clock
    replay_window_seconds: int
    reject_replays: bool
    max_replay_cache_size: int
    _replay_lock: threading.Lock
    _seen_signatures: OrderedDict[tuple[str, str], float]

    def __init__(
        self,
        signing_secret: str,
        clock: Clock | None = None,
        *,
        replay_window_seconds: int = 300,
        reject_replays: bool = False,
        max_replay_cache_size: int = 10_000,
    ):
        """Slack request signature verifier.

        Slack signs its requests using a secret that's unique to your app.
        With the help of signing secrets, your app can more confidently verify
        whether requests from us are authentic.
        https://api.slack.com/authentication/verifying-requests-from-slack
        """
        if not signing_secret or not signing_secret.strip():
            raise ValueError("signing_secret must be a non-empty, non-whitespace string.")
        if isinstance(replay_window_seconds, bool) or replay_window_seconds <= 0:
            raise ValueError("replay_window_seconds must be a positive integer.")
        if isinstance(max_replay_cache_size, bool) or max_replay_cache_size <= 0:
            raise ValueError("max_replay_cache_size must be a positive integer.")
        self.signing_secret = signing_secret
        self.clock = clock or Clock()
        self.replay_window_seconds = replay_window_seconds
        self.reject_replays = reject_replays
        self.max_replay_cache_size = max_replay_cache_size
        self._replay_lock = threading.Lock()
        self._seen_signatures = OrderedDict()

    def is_valid_request(
        self,
        body: str | bytes,
        headers: dict[str, str],
    ) -> bool:
        """Verifies if the given signature is valid."""
        normalized_headers = {k.lower(): v for k, v in headers.items()}
        request_timestamp = normalized_headers.get("x-slack-request-timestamp")
        request_signature = normalized_headers.get("x-slack-signature")
        if not request_timestamp or not request_signature:
            return False
        return self.is_valid(
            body=body,
            timestamp=request_timestamp,
            signature=request_signature,
        )

    def _record_signature(self, timestamp: str, signature: str, now: float) -> bool:
        """Record a verified (timestamp, signature) pair. Return False if already seen within window."""
        key = (timestamp, signature)
        cutoff = now - self.replay_window_seconds
        with self._replay_lock:
            while self._seen_signatures:
                oldest_key, oldest_seen = next(iter(self._seen_signatures.items()))
                if oldest_seen < cutoff:
                    del self._seen_signatures[oldest_key]
                else:
                    break
            if key in self._seen_signatures:
                return False
            self._seen_signatures[key] = now
            while len(self._seen_signatures) > self.max_replay_cache_size:
                self._seen_signatures.popitem(last=False)
        return True

    def is_valid(
        self,
        body: str | bytes,
        timestamp: str,
        signature: str,
    ) -> bool:
        """Verifies if the given signature is valid."""
        ts_obj: Any = timestamp
        sig_obj: Any = signature
        if not isinstance(ts_obj, str) or not isinstance(sig_obj, str):
            return False
        try:
            parsed_timestamp = int(timestamp)
        except (ValueError, TypeError):
            return False

        now = self.clock.now()
        if abs(now - parsed_timestamp) > self.replay_window_seconds:
            return False

        calculated_signature = self.generate_signature(timestamp=timestamp, body=body)
        if calculated_signature is None:
            return False
        if not hmac.compare_digest(calculated_signature, signature):
            return False
        if self.reject_replays:
            return self._record_signature(timestamp, signature, now)
        return True

    def generate_signature(self, *, timestamp: str, body: str | bytes) -> str | None:
        """Generates a signature."""
        if isinstance(body, bytes):
            try:
                body = body.decode("utf-8")
            except UnicodeDecodeError:
                return None

        format_req = str.encode(f"v0:{timestamp}:{body}")
        encoded_secret = str.encode(self.signing_secret)
        request_hash = hmac.new(encoded_secret, format_req, hashlib.sha256).hexdigest()
        return f"v0={request_hash}"

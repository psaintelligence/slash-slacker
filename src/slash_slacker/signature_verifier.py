"""Slack request signature verifier"""

import hashlib
import hmac
from time import time


class Clock:
    def now(self) -> float:
        return time()


class SignatureVerifier:
    def __init__(self, signing_secret: str, clock: Clock | None = None):
        """Slack request signature verifier
        Slack signs its requests using a secret that's unique to your app.
        With the help of signing secrets, your app can more confidently verify
        whether requests from us are authentic.
        https://api.slack.com/authentication/verifying-requests-from-slack
        """
        if not signing_secret or not signing_secret.strip():
            raise ValueError("signing_secret must be a non-empty, non-whitespace string.")
        self.signing_secret = signing_secret
        self.clock = clock or Clock()

    def is_valid_request(
        self,
        body: str | bytes,
        headers: dict[str, str],
    ) -> bool:
        """Verifies if the given signature is valid"""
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

    def is_valid(
        self,
        body: str | bytes,
        timestamp: str,
        signature: str,
    ) -> bool:
        """Verifies if the given signature is valid"""
        if not isinstance(timestamp, str) or not isinstance(signature, str):
            return False
        try:
            parsed_timestamp = int(timestamp)
        except (ValueError, TypeError):
            return False

        if abs(self.clock.now() - parsed_timestamp) > 60 * 5:
            return False

        calculated_signature = self.generate_signature(timestamp=timestamp, body=body)
        if calculated_signature is None:
            return False
        return hmac.compare_digest(calculated_signature, signature)

    def generate_signature(self, *, timestamp: str, body: str | bytes) -> str | None:
        """Generates a signature"""
        if isinstance(body, bytes):
            try:
                body = body.decode("utf-8")
            except UnicodeDecodeError:
                return None

        format_req = str.encode(f"v0:{timestamp}:{body}")
        encoded_secret = str.encode(self.signing_secret)
        request_hash = hmac.new(encoded_secret, format_req, hashlib.sha256).hexdigest()
        return f"v0={request_hash}"

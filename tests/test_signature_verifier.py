import pytest

from slash_slacker.signature_verifier import Clock, SignatureVerifier


class _FixedClock(Clock):
    def __init__(self, now: float):
        self._now = now

    def now(self) -> float:
        return self._now


class TestSignatureVerifier:
    def test_empty_or_whitespace_signing_secret_raises(self):
        with pytest.raises(ValueError, match="signing_secret"):
            SignatureVerifier("")
        with pytest.raises(ValueError, match="signing_secret"):
            SignatureVerifier("   \t\n  ")

    def test_valid_request_str_and_bytes(self):
        clock = _FixedClock(1_700_000_000.0)
        verifier = SignatureVerifier("super-secret", clock=clock)
        ts = "1700000000"
        body = "token=abc&command=%2Fping&text=hello"
        sig = verifier.generate_signature(timestamp=ts, body=body)
        assert sig is not None

        headers = {
            "X-Slack-Request-Timestamp": ts,
            "X-Slack-Signature": sig,
        }
        assert verifier.is_valid_request(body, headers) is True
        assert verifier.is_valid_request(body.encode("utf-8"), headers) is True

    def test_invalid_signature_rejected(self):
        clock = _FixedClock(1_700_000_000.0)
        verifier = SignatureVerifier("super-secret", clock=clock)
        ts = "1700000000"
        body = "token=abc"
        wrong_sig = SignatureVerifier("other-secret", clock=clock).generate_signature(timestamp=ts, body=body)
        assert wrong_sig is not None

        assert verifier.is_valid(body=body, timestamp=ts, signature=wrong_sig) is False
        assert verifier.is_valid(body="tampered", timestamp=ts, signature=wrong_sig) is False
        assert verifier.is_valid_request(body, {}) is False
        assert verifier.is_valid_request(body, {"X-Slack-Request-Timestamp": ts}) is False

    def test_replay_window_enforced(self):
        clock = _FixedClock(1_700_000_000.0)
        verifier = SignatureVerifier("super-secret", clock=clock)
        body = "token=abc"

        # Exactly 300s old is allowed
        ts_ok = str(1_700_000_000 - 300)
        sig_ok = verifier.generate_signature(timestamp=ts_ok, body=body)
        assert sig_ok is not None
        assert verifier.is_valid(body=body, timestamp=ts_ok, signature=sig_ok) is True

        # 301s old is rejected
        ts_old = str(1_700_000_000 - 301)
        sig_old = verifier.generate_signature(timestamp=ts_old, body=body)
        assert sig_old is not None
        assert verifier.is_valid(body=body, timestamp=ts_old, signature=sig_old) is False

        # 301s in the future is rejected
        ts_future = str(1_700_000_000 + 301)
        sig_future = verifier.generate_signature(timestamp=ts_future, body=body)
        assert sig_future is not None
        assert verifier.is_valid(body=body, timestamp=ts_future, signature=sig_future) is False

    @pytest.mark.parametrize("bad_ts", ["not-an-int", "123.45", "", "nan", "inf"])
    def test_non_integer_timestamp_returns_false(self, bad_ts: str):
        verifier = SignatureVerifier("super-secret", clock=_FixedClock(1_700_000_000.0))
        assert verifier.is_valid(body="token=abc", timestamp=bad_ts, signature="v0=deadbeef") is False
        assert (
            verifier.is_valid_request(
                body="token=abc",
                headers={"X-Slack-Request-Timestamp": bad_ts, "X-Slack-Signature": "v0=deadbeef"},
            )
            is False
        )

    def test_non_utf8_body_returns_false(self):
        clock = _FixedClock(1_700_000_000.0)
        verifier = SignatureVerifier("super-secret", clock=clock)
        bad_body = b"\xff\xfe\xfd"
        assert verifier.generate_signature(timestamp="1700000000", body=bad_body) is None
        assert (
            verifier.is_valid_request(
                body=bad_body,
                headers={"X-Slack-Request-Timestamp": "1700000000", "X-Slack-Signature": "v0=deadbeef"},
            )
            is False
        )

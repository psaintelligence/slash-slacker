from slash_slacker.blocks import (
    MAX_BLOCKS_PER_MESSAGE,
    MAX_SECTION_TEXT_LENGTH,
    _make_block_message,
    _split_mrkdwn_text,
)


class TestSplitMrkdwnText:
    def test_short_text_not_split(self):
        assert _split_mrkdwn_text("hello world") == ["hello world"]

    def test_prefers_newline_boundary(self):
        line = "a" * 20
        text = "\n".join([line, line, line, line])
        chunks = _split_mrkdwn_text(text, max_length=45)
        assert all(len(c) <= 45 for c in chunks)
        assert chunks == [f"{line}\n{line}", f"{line}\n{line}"]

    def test_falls_back_to_whitespace_boundary(self):
        text = "word " * 20
        chunks = _split_mrkdwn_text(text.strip(), max_length=24)
        assert all(len(c) <= 24 for c in chunks)
        assert " ".join(chunks) == text.strip()

    def test_hard_splits_long_unbroken_token(self):
        text = "x" * 75
        chunks = _split_mrkdwn_text(text, max_length=30)
        assert chunks == ["x" * 30, "x" * 30, "x" * 15]


class TestMakeBlockMessage:
    def test_empty_inputs_return_empty_dict(self):
        assert _make_block_message(None) == {}
        assert _make_block_message("") == {}
        assert _make_block_message([]) == {}
        assert _make_block_message([""]) == {}
        assert _make_block_message([123]) == {}
        assert _make_block_message({"blocks": []}) == {}

    def test_str_and_visibility_with_text_fallback(self):
        ephemeral = _make_block_message("hello", visible_in_channel=False)
        assert ephemeral == {
            "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": "hello"}}],
            "response_type": "ephemeral",
            "text": "hello",
        }
        visible = _make_block_message("hello", visible_in_channel=True)
        assert visible["response_type"] == "in_channel"
        assert visible["text"] == "hello"

    def test_dict_and_list_with_header(self):
        custom_block = {"type": "divider"}
        msg_dict = _make_block_message(custom_block, header="Title", visible_in_channel=False)
        assert msg_dict["blocks"] == [
            {"type": "header", "text": {"type": "plain_text", "text": "Title"}},
            custom_block,
        ]
        assert msg_dict["text"] == "Title"

        msg_list = _make_block_message(["", "line 1", custom_block, 42], visible_in_channel=True)
        assert msg_list["blocks"] == [
            {"type": "section", "text": {"type": "mrkdwn", "text": "line 1"}},
            custom_block,
        ]
        assert msg_list["response_type"] == "in_channel"
        assert msg_list["text"] == "line 1"

    def test_full_blocks_message_passthrough_not_double_wrapped(self):
        msg = _make_block_message(
            {
                "text": "Summary fallback",
                "blocks": [
                    {"type": "divider"},
                    "Inline text block",
                    {"type": "section", "text": {"type": "mrkdwn", "text": "Rich"}},
                ],
            },
            visible_in_channel=True,
        )
        assert msg["response_type"] == "in_channel"
        assert msg["text"] == "Summary fallback"
        assert len(msg["blocks"]) == 3
        assert msg["blocks"][0] == {"type": "divider"}
        assert msg["blocks"][1]["text"]["text"] == "Inline text block"
        assert msg["blocks"][2]["text"]["text"] == "Rich"

        msg_no_explicit_text = _make_block_message({"blocks": ["First line"]})
        assert msg_no_explicit_text["text"] == "First line"

    def test_fallback_text_truncated(self):
        msg = _make_block_message("z" * 500, visible_in_channel=False)
        assert len(msg["text"]) == 300
        assert msg["text"].endswith("...")

    def test_50_block_limit_enforced(self):
        many_blocks = [f"Block {i}" for i in range(60)]
        msg = _make_block_message(many_blocks, visible_in_channel=False)
        assert len(msg["blocks"]) == MAX_BLOCKS_PER_MESSAGE
        assert "50-block limit" in msg["blocks"][-1]["text"]["text"]

    def test_non_str_scalar_converted(self):
        msg = _make_block_message(123, visible_in_channel=False)
        assert msg["blocks"][0]["text"]["text"] == "123"
        assert msg["text"] == "123"

    def test_long_string_chunked_under_slack_limit(self):
        long_text = "\n".join(f"line {i} " + ("z" * 80) for i in range(60))
        assert len(long_text) > MAX_SECTION_TEXT_LENGTH
        msg = _make_block_message(long_text, visible_in_channel=False)
        assert len(msg["blocks"]) >= 2
        assert all(len(b["text"]["text"]) <= MAX_SECTION_TEXT_LENGTH for b in msg["blocks"])

    def test_long_string_inside_list_chunked(self):
        long_text = "a" * (MAX_SECTION_TEXT_LENGTH + 500)
        msg = _make_block_message([long_text], visible_in_channel=False)
        assert len(msg["blocks"]) == 2
        assert all(len(b["text"]["text"]) <= MAX_SECTION_TEXT_LENGTH for b in msg["blocks"])

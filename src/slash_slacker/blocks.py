from typing import Any, cast

MAX_SECTION_TEXT_LENGTH = 3000
MAX_BLOCKS_PER_MESSAGE = 50
_MAX_FALLBACK_TEXT_LENGTH = 300
_TRUNCATION_NOTICE = "… (output truncated to Slack's 50-block limit)"


def _split_mrkdwn_text(text: str, max_length: int = MAX_SECTION_TEXT_LENGTH) -> list[str]:
    """Split mrkdwn text into chunks of at most ``max_length`` characters."""
    if len(text) <= max_length:
        return [text]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_length:
        window = remaining[:max_length]
        split_at = window.rfind("\n", max_length // 2)
        if split_at == -1:
            split_at = window.rfind("\n")
        if split_at == -1:
            split_at = max(window.rfind(" "), window.rfind("\t"))
        if split_at <= 0:
            split_at = max_length
            chunk = remaining[:split_at]
            remaining = remaining[split_at:]
        else:
            chunk = remaining[:split_at]
            remaining = remaining[split_at + 1 :]
        if chunk:
            chunks.append(chunk)

    if remaining:
        chunks.append(remaining)
    return chunks


def _make_mrkdown_block(mrkdown: str) -> dict[str, Any]:
    """Wraps the mrkdwn in a block kit section block."""
    return {
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": mrkdown,
        },
    }


def _make_mrkdwn_blocks(mrkdown: str) -> list[dict[str, Any]]:
    """Wraps mrkdwn text into one or more section blocks respecting Slack's text limit."""
    return [_make_mrkdown_block(chunk) for chunk in _split_mrkdwn_text(mrkdown)]


def _make_header_block(heading: str) -> dict[str, Any]:
    """Wraps the heading in a block kit header block."""
    return {
        "type": "header",
        "text": {
            "type": "plain_text",
            "text": heading,
        },
    }


def _extract_fallback_text(blocks: list[dict[str, Any]], explicit_text: str | None = None) -> str:
    """Derive a plain-text fallback string for notifications and accessibility."""
    candidate = explicit_text.strip() if isinstance(explicit_text, str) and explicit_text.strip() else ""
    if not candidate:
        for block in blocks:
            if block.get("type") in ("header", "section"):
                text_obj: Any = block.get("text")
                if isinstance(text_obj, dict):
                    text_dict = cast(dict[str, Any], text_obj)
                    raw_text: Any = text_dict.get("text")
                    if isinstance(raw_text, str) and raw_text.strip():
                        candidate = raw_text.strip()
                        break
    if not candidate:
        return ""
    if len(candidate) > _MAX_FALLBACK_TEXT_LENGTH:
        return f"{candidate[: _MAX_FALLBACK_TEXT_LENGTH - 3]}..."
    return candidate


def _format_block_list(items: list[Any]) -> list[dict[str, Any]]:
    formatted_blocks: list[dict[str, Any]] = []
    for block in items:
        if isinstance(block, str):
            if block == "":
                continue
            formatted_blocks.extend(_make_mrkdwn_blocks(block))
        elif isinstance(block, dict):
            formatted_blocks.append(cast(dict[str, Any], block))
    return formatted_blocks


def _make_block_message(  # pyright: ignore[reportUnusedFunction]
    blocks: Any,
    header: str | None = None,
    visible_in_channel: bool = True,
) -> dict[str, Any]:
    """Generate Slack Block Kit messages from strings, blocks, block lists, or message dicts.

    - ``str`` -> Wrapped in one or more ``mrkdwn`` section blocks (split at 3,000 chars).
    - ``{"blocks": [...], ...}`` -> Passed through without double-wrapping (preserving optional ``text``).
    - ``dict`` (single block with ``"type"``) -> Wrapped in a top-level ``blocks`` list.
    - ``list`` -> String items converted to ``mrkdwn`` sections; dict items kept as-is.
    """
    output_blocks: list[dict[str, Any]] = []
    explicit_text: str | None = None
    if blocks is None or blocks == "":
        return {}

    if isinstance(blocks, dict):
        blocks_dict = cast(dict[str, Any], blocks)
        raw_inner: Any = blocks_dict.get("blocks")
        if "blocks" in blocks_dict and "type" not in blocks_dict and isinstance(raw_inner, list):
            raw_text: Any = blocks_dict.get("text")
            if isinstance(raw_text, str):
                explicit_text = raw_text
            output_blocks = _format_block_list(cast(list[Any], raw_inner))
        else:
            output_blocks = [blocks_dict]
    elif isinstance(blocks, list):
        output_blocks = _format_block_list(cast(list[Any], blocks))
    else:
        text = str(blocks)
        if not text:
            return {}
        output_blocks = _make_mrkdwn_blocks(text)

    if header:
        output_blocks = [_make_header_block(header)] + output_blocks
    if not output_blocks:
        return {}

    if len(output_blocks) > MAX_BLOCKS_PER_MESSAGE:
        output_blocks = [*output_blocks[: MAX_BLOCKS_PER_MESSAGE - 1], _make_mrkdown_block(_TRUNCATION_NOTICE)]

    result: dict[str, Any] = {
        "blocks": output_blocks,
        "response_type": "in_channel" if visible_in_channel else "ephemeral",
    }
    fallback_text = _extract_fallback_text(output_blocks, explicit_text)
    if fallback_text:
        result["text"] = fallback_text
    return result

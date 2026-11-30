"""Bộ tách ô câu chuẩn JobShield v4 và căn tọa độ đa nền tảng (Python code point + UTF-16)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, TypedDict


class SegmentV2(TypedDict):
    id: str
    text: str
    start: int
    end: int
    utf16_start: int
    utf16_end: int
    line_index: int


ABBREVIATIONS: frozenset[str] = frozenset(
    {
        "tp",
        "tnhh",
        "cp",
        "sđt",
        "sdt",
        "p",
        "q",
        "tx",
        "tt",
        "mr",
        "ms",
        "mrs",
        "dr",
        "ths",
        "ts",
        "th",
        "a/c",
        "đ/c",
    }
)

_URL_EMAIL_RE = re.compile(
    r"(?:https?://\S+|www\.\S+|zalo\.me/\S+|t\.me/\S+|[\w.+-]+@[\w-]+\.[\w.-]+)",
    re.IGNORECASE,
)


def _is_ascii_digit(ch: str) -> bool:
    return "0" <= ch <= "9"


def _validate_and_build_utf16_offsets(text: str) -> list[int] | None:
    """Kiểm tra hợp lệ chuỗi & trả mảng offset UTF-16 nếu có ký tự ngoài BMP (None nếu 1-1)."""
    if "\x00" in text:
        raise ValueError("Nội dung chứa ký tự null không hợp lệ.")
    try:
        utf16_units = len(text.encode("utf-16-le")) // 2
    except UnicodeEncodeError as exc:
        raise ValueError("Nội dung chứa ký tự surrogate UTF-16 không hợp lệ.") from exc

    if utf16_units == len(text):
        return None

    offsets = [0] * (len(text) + 1)
    acc = 0
    for idx, ch in enumerate(text):
        acc += 2 if ord(ch) > 0xFFFF else 1
        offsets[idx + 1] = acc
    return offsets


def _is_inside_url_or_email(line: str, dot_idx: int) -> bool:
    for match in _URL_EMAIL_RE.finditer(line):
        if match.start() <= dot_idx < match.end() - 1:
            return True
    return False


def _is_decimal_or_money_dot(line: str, dot_idx: int) -> bool:
    return (
        dot_idx > 0
        and dot_idx + 1 < len(line)
        and _is_ascii_digit(line[dot_idx - 1])
        and _is_ascii_digit(line[dot_idx + 1])
    )


def _is_ordinal_at_segment_start(line: str, seg_start: int, dot_idx: int) -> bool:
    prefix = line[seg_start:dot_idx].strip()
    return 0 < len(prefix) <= 3 and all(_is_ascii_digit(ch) for ch in prefix)


def _is_abbreviation_before(line: str, dot_idx: int) -> bool:
    i = dot_idx - 1
    while i >= 0 and (line[i].isalnum() or line[i] in "_/"):
        i -= 1
    return line[i + 1 : dot_idx].lower() in ABBREVIATIONS


def _split_line_spans(line: str, base_offset: int) -> list[tuple[int, int]]:
    """Tách 1 dòng (không chứa newline) thành các khoảng (start, end) trên raw_text."""
    n = len(line)
    left = 0
    while left < n and line[left].isspace():
        left += 1
    right = n
    while right > left and line[right - 1].isspace():
        right -= 1
    if left >= right:
        return []

    spans: list[tuple[int, int]] = []
    seg_start = left
    i = left

    while i < right:
        ch = line[i]
        if ch == ";":
            if i + 1 < right and line[i + 1].isspace():
                seg_end = i + 1
                while seg_end > seg_start and line[seg_end - 1].isspace():
                    seg_end -= 1
                if seg_end > seg_start:
                    spans.append((base_offset + seg_start, base_offset + seg_end))
                seg_start = i + 1
                while seg_start < right and line[seg_start].isspace():
                    seg_start += 1
                i = seg_start
                continue
            i += 1
            continue

        if ch in ".!?":
            punct_end = i + 1
            while punct_end < right and line[punct_end] in ".!?":
                punct_end += 1

            if punct_end < right and line[punct_end].isspace():
                is_single_dot = ch == "." and punct_end == i + 1
                skip = is_single_dot and (
                    _is_decimal_or_money_dot(line, i)
                    or _is_ordinal_at_segment_start(line, seg_start, i)
                    or _is_abbreviation_before(line, i)
                    or _is_inside_url_or_email(line, i)
                )
                if not skip:
                    seg_end = punct_end
                    while seg_end > seg_start and line[seg_end - 1].isspace():
                        seg_end -= 1
                    if seg_end > seg_start:
                        spans.append((base_offset + seg_start, base_offset + seg_end))
                    seg_start = punct_end
                    while seg_start < right and line[seg_start].isspace():
                        seg_start += 1
                    i = seg_start
                    continue

            i = punct_end
            continue

        i += 1

    if seg_start < right:
        seg_end = right
        while seg_end > seg_start and line[seg_end - 1].isspace():
            seg_end -= 1
        if seg_end > seg_start:
            spans.append((base_offset + seg_start, base_offset + seg_end))

    return spans


def split_segments_v2(raw_text: str) -> list[SegmentV2]:
    """Tách raw_text thành danh sách ô câu c1..cN kèm tọa độ Python và UTF-16."""
    utf16_offsets = _validate_and_build_utf16_offsets(raw_text)
    if not raw_text or not raw_text.strip():
        return []

    segments: list[SegmentV2] = []
    pos = 0
    n = len(raw_text)
    line_idx = 0
    cid = 1

    while pos <= n:
        nl_idx = raw_text.find("\n", pos)
        if nl_idx == -1:
            line_raw = raw_text[pos:n]
            next_pos = n + 1
        else:
            line_end = nl_idx - 1 if (nl_idx > pos and raw_text[nl_idx - 1] == "\r") else nl_idx
            line_raw = raw_text[pos:line_end]
            next_pos = nl_idx + 1

        if line_raw.strip():
            for s, e in _split_line_spans(line_raw, pos):
                u16_s = s if utf16_offsets is None else utf16_offsets[s]
                u16_e = e if utf16_offsets is None else utf16_offsets[e]
                segments.append(
                    {
                        "id": f"c{cid}",
                        "text": raw_text[s:e],
                        "start": s,
                        "end": e,
                        "utf16_start": u16_s,
                        "utf16_end": u16_e,
                        "line_index": line_idx,
                    }
                )
                cid += 1
            line_idx += 1

        pos = next_pos

    return segments


def align_segments_to_raw_text(
    raw_text: str | None = None,
    sentences: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[str, list[SegmentV2]]:
    """Chuẩn hóa đầu vào (chỉ raw_text, raw_text + sentences, hoặc chỉ sentences) về SegmentV2."""
    if raw_text is None and not sentences:
        raise ValueError("Cần cung cấp raw_text hoặc danh sách sentences.")

    if not sentences:
        assert raw_text is not None
        return raw_text, split_segments_v2(raw_text)

    cleaned_items: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    for item in sentences:
        seg_id = str(item.get("id", "")).strip()
        seg_text_raw = str(item.get("text", ""))
        if "\x00" in seg_id or "\x00" in seg_text_raw:
            raise ValueError("Nội dung chứa ký tự null không hợp lệ.")
        seg_text = seg_text_raw.strip()
        if not seg_id or not seg_text:
            raise ValueError("ID và nội dung câu phải có giá trị.")
        if seg_id in seen_ids:
            raise ValueError(f"ID câu bị trùng: {seg_id}")
        seen_ids.add(seg_id)
        cleaned_items.append((seg_id, seg_text))

    resolved_raw = (
        "\n".join(text for _, text in cleaned_items) if raw_text is None else raw_text
    )
    utf16_offsets = _validate_and_build_utf16_offsets(resolved_raw)

    aligned: list[SegmentV2] = []
    pos = 0
    n = len(resolved_raw)
    line_idx = 0

    for idx, (seg_id, seg_text) in enumerate(cleaned_items):
        prev_end = pos
        while pos < n and resolved_raw[pos].isspace():
            pos += 1
        if not resolved_raw.startswith(seg_text, pos):
            raise ValueError(
                f"Câu {seg_id!r} không khớp tuần tự với raw_text tại vị trí {pos}."
            )
        if idx > 0 and "\n" in resolved_raw[prev_end:pos]:
            line_idx += 1

        start = pos
        end = pos + len(seg_text)
        pos = end
        u16_s = start if utf16_offsets is None else utf16_offsets[start]
        u16_e = end if utf16_offsets is None else utf16_offsets[end]
        aligned.append(
            {
                "id": seg_id,
                "text": resolved_raw[start:end],
                "start": start,
                "end": end,
                "utf16_start": u16_s,
                "utf16_end": u16_e,
                "line_index": line_idx,
            }
        )

    if resolved_raw[pos:].strip():
        raise ValueError("Còn sót ký tự không khoảng trắng ở cuối raw_text chưa thuộc câu nào.")

    return resolved_raw, aligned

"""Markdown 笔记的扫描、索引、读取与搜索（A3）。

数据主权（见 docs/DECISIONS.md D19–D22）：
- ``vault/notes`` 下的 Markdown 是笔记正文的唯一权威来源；
- 本模块只读笔记文件，绝不写入、重命名或删除它们；
- ``NoteIndex`` 只保存可重建的元数据，清空后重新扫描即可恢复；
- 任何相对路径都要先解析，并确认仍在笔记根目录内，才允许读取。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import get_close_matches
from pathlib import Path
from urllib.parse import urlparse

import yaml
from django.conf import settings
from django.db import transaction

from .models import NoteIndex, Topic

NOTE_SUFFIX = ".md"
SKIP_DIR_NAMES = {".obsidian", ".trash", ".git", ".stversions"}
FRONTMATTER_RE = re.compile(
    r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL
)
HEADING_RE = re.compile(r"^[ \t]{0,3}#[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)
SNIPPET_PADDING = 40


class NoteError(Exception):
    """笔记读取失败的基类。"""


class UnsafeNotePath(NoteError):
    """路径越界、类型不对或文件不存在。"""


class NoteTooLarge(NoteError):
    """文件超过 NOTES_MAX_BYTES。"""


@dataclass
class ParsedNote:
    """一篇 Markdown 笔记的解析结果（正文来自文件，不写入数据库）。"""

    note_id: str
    relative_path: str
    title: str
    topic_slugs: list[str]
    kind: str
    provenance: str
    updated_at: datetime
    body: str
    sources: list[str]
    warnings: list[str] = field(default_factory=list)


@dataclass
class RebuildReport:
    """重建索引的结果摘要。"""

    created: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0
    skipped: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.created + self.updated + self.unchanged

    def summary(self) -> str:
        return (
            f"新增 {self.created}，更新 {self.updated}，未变 {self.unchanged}，"
            f"删除 {self.removed}，跳过 {self.skipped}"
        )


@dataclass
class SearchHit:
    """一条搜索结果；snippet 为空表示命中标题或主题。"""

    note: NoteIndex
    snippet: str = ""
    matched: str = "meta"


@dataclass
class SearchResult:
    query: str
    hits: list[SearchHit] = field(default_factory=list)
    truncated: bool = False


def notes_root() -> Path:
    """返回解析后的笔记根目录（不保证存在）。"""
    return Path(settings.NOTES_ROOT).resolve()


def max_note_bytes() -> int:
    return int(getattr(settings, "NOTES_MAX_BYTES", 2 * 1024 * 1024))


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _read_text(path: Path) -> tuple[str, list[str]]:
    """按 UTF-8 → GB18030 顺序解码；始终不修改文件。"""
    size = path.stat().st_size
    limit = max_note_bytes()
    if size > limit:
        raise NoteTooLarge(f"文件 {size} 字节，超过 {limit} 字节上限")
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding), []
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), ["文件编码无法识别，可能有乱码"]


def split_frontmatter(text: str) -> tuple[dict, str, list[str]]:
    """拆出 YAML frontmatter 与正文；解析失败只告警，不中断索引。"""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text, []
    body = text[match.end() :]
    try:
        data = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        detail = str(exc).splitlines()[0] if str(exc) else "YAML 语法错误"
        return {}, body, [f"frontmatter 解析失败（{detail}），已忽略元数据"]
    if data is None:
        return {}, body, []
    if not isinstance(data, dict):
        return {}, body, ["frontmatter 不是键值对结构，已忽略元数据"]
    return data, body, []


def _clean_text(value, fallback: str = "") -> str:
    if value is None:
        return fallback
    text = str(value).strip()
    return text or fallback


def _as_list(value) -> list[str]:
    """把列表或中英文逗号分隔的字符串统一成去重列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,，]", value)
    elif isinstance(value, (list, tuple)):
        parts = [str(item) for item in value]
    else:
        parts = [str(value)]
    result: list[str] = []
    for part in parts:
        item = part.strip()
        if item and item not in result:
            result.append(item)
    return result


def _allowed(value, choices: list[str], default: str, label: str, warnings: list[str]) -> str:
    text = _clean_text(value).lower()
    if not text:
        return default
    if text in choices:
        return text
    warnings.append(f"{label}「{value}」不在允许范围，已按默认值 {default} 处理")
    return default


def _http_sources(value, warnings: list[str]) -> list[str]:
    urls: list[str] = []
    for item in _as_list(value):
        parsed = urlparse(item)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            urls.append(item)
        else:
            warnings.append(f"来源链接「{item}」不是 http/https 地址，已忽略")
    return urls


def _guess_title(frontmatter: dict, body: str, path: Path) -> str:
    title = _clean_text(frontmatter.get("title"))
    if title:
        return title
    heading = HEADING_RE.search(body)
    if heading:
        return heading.group(1).strip()
    return path.stem


def _note_id(frontmatter: dict, relative_path: str, warnings: list[str]) -> str:
    raw = _clean_text(frontmatter.get("id"))
    if raw and len(raw) <= 100:
        return raw
    if raw:
        warnings.append("frontmatter id 超过 100 字符，已改用自动 ID")
    digest = hashlib.sha1(relative_path.encode("utf-8")).hexdigest()[:12]
    return f"auto-{digest}"


def resolve_note_path(relative_path: str) -> Path:
    """把相对路径安全地解析为笔记文件路径，越界即拒绝。"""
    if not relative_path or "\x00" in relative_path:
        raise UnsafeNotePath("路径为空或包含非法字符")
    candidate = Path(relative_path)
    if candidate.is_absolute() or candidate.drive or candidate.root:
        raise UnsafeNotePath("只允许笔记目录内的相对路径")
    if any(part == ".." for part in candidate.parts):
        raise UnsafeNotePath("路径不能包含 ..")
    if candidate.suffix.lower() != NOTE_SUFFIX:
        raise UnsafeNotePath("只允许读取 .md 文件")
    root = notes_root()
    try:
        target = (root / candidate).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise UnsafeNotePath("笔记文件不存在或无法解析") from exc
    if not _is_within(target, root):
        raise UnsafeNotePath("路径超出笔记目录")
    if not target.is_file():
        raise UnsafeNotePath("笔记文件不存在")
    return target


def parse_note(relative_path: str) -> ParsedNote:
    """解析一篇笔记的元数据与正文；调用前会做路径安全检查。"""
    path = resolve_note_path(relative_path)
    text, warnings = _read_text(path)
    frontmatter, body, fm_warnings = split_frontmatter(text)
    warnings.extend(fm_warnings)

    kind = _allowed(
        frontmatter.get("kind"),
        [choice.value for choice in NoteIndex.Kind],
        NoteIndex.Kind.LEARNING,
        "笔记类型",
        warnings,
    )
    provenance = _allowed(
        frontmatter.get("provenance"),
        [choice.value for choice in NoteIndex.Provenance],
        NoteIndex.Provenance.HUMAN,
        "来源",
        warnings,
    )
    title = _guess_title(frontmatter, body, path)
    if len(title) > 200:
        warnings.append("标题超过 200 字符，已截断显示")
        title = title[:200]

    topic_slugs = _as_list(frontmatter.get("topics") or frontmatter.get("topic"))
    sources = _http_sources(frontmatter.get("sources"), warnings)
    updated_at = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)

    return ParsedNote(
        note_id=_note_id(frontmatter, relative_path, warnings),
        relative_path=relative_path,
        title=title,
        topic_slugs=topic_slugs,
        kind=kind,
        provenance=provenance,
        updated_at=updated_at,
        body=body,
        sources=sources,
        warnings=warnings,
    )


def read_note(relative_path: str) -> ParsedNote:
    """读取一篇笔记（正文 + 元数据），供详情页与搜索使用。"""
    return parse_note(relative_path)


def _iter_note_files(root: Path):
    """按路径排序遍历笔记文件，跳过隐藏目录与指向目录外的符号链接。"""
    if not root.is_dir():
        return
    for path in sorted(root.rglob(f"*{NOTE_SUFFIX}")):
        try:
            parts = path.relative_to(root).parts
        except ValueError:
            continue
        if any(part.startswith(".") or part in SKIP_DIR_NAMES for part in parts):
            continue
        try:
            target = path.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if not _is_within(target, root) or not target.is_file():
            continue
        yield target


def _differs(row: NoteIndex, note: ParsedNote, topics: list[Topic]) -> bool:
    if row.relative_path != note.relative_path:
        return True
    if (row.title, row.kind, row.provenance) != (note.title, note.kind, note.provenance):
        return True
    if row.updated_at != note.updated_at:
        return True
    return {topic.pk for topic in row.topics.all()} != {topic.pk for topic in topics}


def rebuild_index(*, dry_run: bool = False) -> RebuildReport:
    """按笔记目录全量同步索引；只读写数据库索引，绝不动笔记文件。"""
    report = RebuildReport()
    root = notes_root()
    if not root.is_dir():
        report.warnings.append(f"笔记目录不存在：{root}；索引保持不变")
        return report

    parsed: dict[str, ParsedNote] = {}
    for path in _iter_note_files(root):
        relative_path = path.relative_to(root).as_posix()
        try:
            note = parse_note(relative_path)
        except NoteError as exc:
            report.skipped += 1
            report.warnings.append(f"{relative_path}：{exc}")
            continue
        except OSError as exc:
            report.skipped += 1
            report.warnings.append(f"{relative_path}：读取失败（{exc}）")
            continue
        if note.note_id in parsed:
            report.skipped += 1
            report.warnings.append(
                f"{relative_path}：笔记 ID「{note.note_id}」与 "
                f"{parsed[note.note_id].relative_path} 重复，已跳过"
            )
            continue
        parsed[note.note_id] = note
        for warning in note.warnings:
            report.warnings.append(f"{relative_path}：{warning}")

    topics_by_slug = {topic.slug: topic for topic in Topic.objects.all()}
    with transaction.atomic():
        existing = list(NoteIndex.objects.prefetch_related("topics").all())
        by_id = {row.note_id: row for row in existing}

        # 文件已删除，或 frontmatter id 已变化：旧索引行失效
        for row in existing:
            if row.note_id not in parsed:
                if not dry_run:
                    row.delete()
                report.removed += 1

        for note in parsed.values():
            topics: list[Topic] = []
            for slug in note.topic_slugs:
                topic = topics_by_slug.get(slug)
                if topic is None:
                    # 拼写错误很难靠肉眼发现，这里给出最接近的已录入短名
                    close = get_close_matches(slug, topics_by_slug, n=1)
                    hint = f"（最接近的已有短名：{close[0]}）" if close else ""
                    report.warnings.append(
                        f"{note.relative_path}：主题「{slug}」尚未录入，已跳过{hint}"
                    )
                else:
                    topics.append(topic)

            row = by_id.get(note.note_id)
            created = row is None
            if created:
                row = NoteIndex(note_id=note.note_id, relative_path=note.relative_path)
            changed = created or _differs(row, note, topics)
            if not changed:
                report.unchanged += 1
                continue
            row.note_id = note.note_id
            row.relative_path = note.relative_path
            row.title = note.title
            row.kind = note.kind
            row.provenance = note.provenance
            row.updated_at = note.updated_at
            if not dry_run:
                row.save()
                row.topics.set(topics)
            if created:
                report.created += 1
            else:
                report.updated += 1

    return report


def _snippet(body: str, query: str) -> str:
    """截取命中位置附近的上下文，压缩空白便于列表展示。"""
    match = re.search(re.escape(query), body, re.IGNORECASE)
    if not match:
        return ""
    start = max(match.start() - SNIPPET_PADDING, 0)
    end = min(match.end() + SNIPPET_PADDING, len(body))
    text = re.sub(r"\s+", " ", body[start:end]).strip()
    prefix = "…" if start else ""
    suffix = "…" if end < len(body) else ""
    return f"{prefix}{text}{suffix}"


def search_notes(query: str, *, limit: int = 100) -> SearchResult:
    """中文包含匹配：先命中标题/主题，再扫描正文；文件正文不写入数据库。"""
    text = (query or "").strip()
    rows = list(NoteIndex.objects.prefetch_related("topics").all())
    if not text:
        return SearchResult(
            query="",
            hits=[SearchHit(note=row) for row in rows[:limit]],
            truncated=len(rows) > limit,
        )

    pattern = re.compile(re.escape(text), re.IGNORECASE)
    meta_hits: list[SearchHit] = []
    body_hits: list[SearchHit] = []
    for row in rows:
        labels = [row.title]
        for topic in row.topics.all():
            labels.extend([topic.name, topic.slug])
        if any(pattern.search(label) for label in labels):
            meta_hits.append(SearchHit(note=row, matched="meta"))
            continue
        try:
            note = read_note(row.relative_path)
        except NoteError:
            continue
        if pattern.search(note.body):
            body_hits.append(
                SearchHit(
                    note=row, snippet=_snippet(note.body, text), matched="body"
                )
            )

    hits = meta_hits + body_hits
    return SearchResult(query=text, hits=hits[:limit], truncated=len(hits) > limit)



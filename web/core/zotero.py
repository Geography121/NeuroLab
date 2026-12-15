"""Zotero Local API 的只读客户端与可重建缓存同步（A5）。

硬性边界（见 docs/DECISIONS.md D30–D34）：

- Zotero 是论文、PDF 与批注的唯一主库；这里只读取基础元数据；
- 只向 ``127.0.0.1`` / ``localhost`` 的 Local API 发 GET，不发送任何写请求；
- 缓存必须绑定 ``Zotero-Server-ID``；Server ID 改变时隔离旧缓存；
- 分页读取到结束；达到安全上限时明确报“缓存不完整”，绝不静默截断；
- 不在日志、页面或 Git 文档中输出真实文献标题、DOI 等个人元数据。
"""

from __future__ import annotations

import http.client
import json
import re
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import ZoteroCacheState, ZoteroItem

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
SERVER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
ITEM_KEY_RE = re.compile(r"^[A-Z0-9]{1,32}$")
YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2}|2100)\b")
SKIP_ITEM_TYPES = {"attachment", "note", "annotation"}

PROBE_OK = "ok"
PROBE_DISABLED = "disabled"
PROBE_UNREACHABLE = "unreachable"
PROBE_NO_SERVER_ID = "no-server-id"
PROBE_ERROR = "error"

DEFAULT_API_ROOT = "http://127.0.0.1:23119/api/"


class ZoteroError(Exception):
    """Zotero 读取失败的基类；消息可直接展示给用户。"""


class ZoteroUnavailable(ZoteroError):
    """Zotero 未启动、Local API 未启用或网络不可用。"""

    def __init__(self, message: str, status: str = PROBE_ERROR):
        super().__init__(message)
        self.status = status


class ZoteroProtocolError(ZoteroError):
    """响应格式、地址或安全限制不符合预期。"""


class ZoteroServerChanged(ZoteroProtocolError):
    """同步过程中 Zotero Server ID 发生变化。"""


class ZoteroSyncIncomplete(ZoteroError):
    """读取被安全上限中止，缓存没有更新。"""


@dataclass(frozen=True)
class ProbeResult:
    """一次 /api/ 探测的结果。"""

    status: str
    message: str
    server_id: str = ""
    api_version: str = ""

    @property
    def ok(self) -> bool:
        return self.status == PROBE_OK


@dataclass
class CacheOwnership:
    """缓存是否可展示的判定结果。"""

    probe: ProbeResult
    state: ZoteroCacheState | None
    trusted: bool
    notice: str = ""


@dataclass
class SyncReport:
    """一次成功同步的摘要（只记录数量，不记录文献内容）。"""

    created: int = 0
    skipped: int = 0
    fetched: int = 0
    pages: int = 0
    server_id: str = ""
    synced_at: object | None = None

    def summary(self) -> str:
        text = f"新增 {self.created} 条，读取 {self.fetched} 条，共 {self.pages} 页"
        if self.skipped:
            text += f"，跳过 {self.skipped} 条无法识别的条目"
        return text


class _NoRedirect(HTTPRedirectHandler):
    """拒绝跟随重定向，避免被本机其他服务带离预期地址。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ZoteroProtocolError("Zotero API 返回重定向，已拒绝跟随。")


def _setting(name: str, default):
    return getattr(settings, name, default)


def api_root() -> str:
    """校验并返回固定的 Local API 根地址，只允许本机回环地址。"""
    raw = str(_setting("ZOTERO_API_ROOT", DEFAULT_API_ROOT)).strip()
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise ZoteroProtocolError("Zotero API 地址格式无效。") from exc

    if parts.scheme != "http":
        raise ZoteroProtocolError("Zotero API 只允许使用 http 本机地址。")
    if (parts.hostname or "").lower() not in LOOPBACK_HOSTS:
        raise ZoteroProtocolError(
            "Zotero API 地址必须指向本机回环地址（127.0.0.1、localhost 或 ::1）。"
        )
    if parts.username or parts.password:
        raise ZoteroProtocolError("Zotero API 地址不能包含用户名或密码。")
    if parts.query or parts.fragment:
        raise ZoteroProtocolError("Zotero API 地址不能包含查询参数或片段。")

    path = parts.path or "/"
    if not path.endswith("/"):
        path += "/"
    if not path.endswith("/api/"):
        raise ZoteroProtocolError("Zotero API 根地址必须以 /api/ 结尾。")

    return urlunsplit(("http", parts.netloc, path, "", ""))


def _headers() -> dict[str, str]:
    return {
        "Accept": "application/json",
        "Zotero-API-Version": "3",
        "User-Agent": "NeuroLab/0.2 (local read-only)",
    }


def _timeout(name: str, default: float) -> float:
    try:
        value = float(_setting(name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _open(request: Request, timeout: float):
    return build_opener(_NoRedirect()).open(request, timeout=timeout)


def _http_error_message(code: int) -> str:
    if code == 403:
        return (
            "Zotero Local API 未启用。请在 Zotero 设置 → 高级中勾选"
            "「允许其他应用程序与本机 Zotero 通信」。"
        )
    return f"Zotero 返回 HTTP {code}，未读取数据。"


def probe() -> ProbeResult:
    """请求 ``/api/`` 并读取 Zotero-Server-ID；任何异常都转为友好状态。"""
    try:
        root = api_root()
    except ZoteroProtocolError as exc:
        return ProbeResult(PROBE_ERROR, str(exc))

    request = Request(root, headers=_headers(), method="GET")
    try:
        with _open(request, _timeout("ZOTERO_TIMEOUT", 1.5)) as response:
            server_id = (response.headers.get("Zotero-Server-ID") or "").strip()
            api_version = (response.headers.get("Zotero-API-Version") or "").strip()
            # /api/ 的正文只有一句提示；读少量后关闭连接，避免无意义占用。
            response.read(256)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        status = PROBE_DISABLED if code == 403 else PROBE_ERROR
        return ProbeResult(status, _http_error_message(code))
    except ZoteroProtocolError as exc:
        return ProbeResult(PROBE_ERROR, str(exc))
    except (URLError, TimeoutError, OSError, http.client.HTTPException):
        return ProbeResult(
            PROBE_UNREACHABLE,
            "Zotero 未启动，或本机 Local API 端口不可达。",
        )
    except Exception:
        # 不把异常细节（可能包含本机路径或响应内容）带到页面。
        return ProbeResult(PROBE_ERROR, "读取 Zotero Local API 时发生未知错误。")

    if not server_id:
        return ProbeResult(
            PROBE_NO_SERVER_ID,
            "Zotero 未返回 Zotero-Server-ID，无法确认缓存属于哪个资料库。",
        )
    if not SERVER_ID_RE.fullmatch(server_id):
        return ProbeResult(
            PROBE_ERROR,
            "Zotero 返回的 Server ID 格式无法识别，未建立缓存。",
        )
    if api_version and api_version != "3":
        return ProbeResult(
            PROBE_ERROR,
            f"Zotero Local API 版本为 {api_version}，当前只支持 v3。",
        )
    return ProbeResult(
        PROBE_OK,
        "已连接 Zotero Local API。",
        server_id=server_id,
        api_version=api_version,
    )


def _fetch_json(
    url: str, expected_server_id: str, timeout: float
) -> tuple[list[dict], int | None]:
    """读取一个 JSON 数组页面，并校验每个响应的 Server ID。"""
    request = Request(url, headers=_headers(), method="GET")
    total_header = None
    try:
        with _open(request, timeout) as response:
            server_id = (response.headers.get("Zotero-Server-ID") or "").strip()
            if not server_id or server_id != expected_server_id:
                raise ZoteroServerChanged(
                    "Zotero Server ID 在读取过程中发生变化，已中止同步，旧缓存未改动。"
                )
            total_header = response.headers.get("Total-Results")
            max_bytes = int(_setting("ZOTERO_MAX_RESPONSE_BYTES", 8 * 1024 * 1024))
            content_length = response.headers.get("Content-Length")
            if content_length:
                try:
                    if int(content_length) > max_bytes:
                        raise ZoteroProtocolError(
                            "Zotero 响应超过安全大小上限，未写入缓存。"
                        )
                except ValueError:
                    pass
            raw = response.read(max_bytes + 1)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        raise ZoteroUnavailable(_http_error_message(code)) from exc
    except ZoteroError:
        raise
    except (URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        raise ZoteroUnavailable(
            "无法连接 Zotero Local API，旧缓存未改动。", PROBE_UNREACHABLE
        ) from exc
    except Exception as exc:
        raise ZoteroProtocolError("读取 Zotero 响应失败，未写入缓存。") from exc

    max_bytes = int(_setting("ZOTERO_MAX_RESPONSE_BYTES", 8 * 1024 * 1024))
    if len(raw) > max_bytes:
        raise ZoteroProtocolError("Zotero 响应超过安全大小上限，未写入缓存。")

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ZoteroProtocolError("Zotero 返回的 JSON 无法解析，未写入缓存。") from exc
    if not isinstance(payload, list):
        raise ZoteroProtocolError("Zotero 返回的条目不是 JSON 数组，未写入缓存。")

    total_results = None
    if total_header:
        try:
            total_results = int(total_header)
        except ValueError as exc:
            raise ZoteroProtocolError("Zotero 的 Total-Results 响应头无效。") from exc
        if total_results < 0:
            raise ZoteroProtocolError("Zotero 的 Total-Results 响应头无效。")
    return payload, total_results


def _raw_key(raw: object) -> str:
    if not isinstance(raw, dict):
        return ""
    data = raw.get("data")
    return str(
        raw.get("key") or (data.get("key") if isinstance(data, dict) else "") or ""
    ).strip().upper()


def fetch_top_items(server_id: str) -> tuple[list[dict], int, int | None]:
    """分页读取 /items/top，直到结束；任何安全上限都明确抛错。"""
    limit = int(_setting("ZOTERO_PAGE_LIMIT", 100))
    max_pages = int(_setting("ZOTERO_MAX_PAGES", 500))
    max_items = int(_setting("ZOTERO_MAX_ITEMS", 50000))
    limit = max(1, limit)
    max_pages = max(1, max_pages)
    max_items = max(1, max_items)

    base = f"{api_root()}users/0/items/top"
    items: list[dict] = []
    seen_keys: set[str] = set()
    total_results: int | None = None
    start = 0
    pages = 0
    timeout = _timeout("ZOTERO_SYNC_TIMEOUT", 5.0)

    while True:
        if pages >= max_pages:
            raise ZoteroSyncIncomplete(
                f"分页达到安全上限 {max_pages} 页，缓存不完整，未更新。"
            )
        query = urlencode({"limit": limit, "start": start})
        page, page_total = _fetch_json(f"{base}?{query}", server_id, timeout)
        pages += 1

        if page_total is not None:
            if total_results is None:
                total_results = page_total
            elif page_total != total_results:
                raise ZoteroProtocolError(
                    "Zotero 的分页总数在读取过程中发生变化，缓存未更新。"
                )
            if total_results > max_items:
                raise ZoteroSyncIncomplete(
                    f"Zotero 报告 {total_results} 条，超过安全上限 {max_items} 条，"
                    "缓存不完整，未更新。"
                )

        if not page:
            break

        for raw in page:
            key = _raw_key(raw)
            if key:
                if key in seen_keys:
                    raise ZoteroSyncIncomplete(
                        "Zotero 分页返回了重复条目，缓存不完整，未更新。"
                    )
                seen_keys.add(key)

        items.extend(page)
        if len(items) > max_items:
            raise ZoteroSyncIncomplete(
                f"读取条目超过安全上限 {max_items} 条，缓存不完整，未更新。"
            )
        if total_results is not None and len(items) >= total_results:
            break
        if len(page) < limit:
            break
        start += len(page)

    if total_results is not None and len(items) < total_results:
        raise ZoteroSyncIncomplete(
            f"Zotero 报告 {total_results} 条，但只读取到 {len(items)} 条，"
            "缓存不完整，未更新。"
        )
    return items, pages, total_results


def _clean_text(value: object, limit: int) -> str:
    if value is None:
        return ""
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text[:limit]


def _year(meta: object, data: dict) -> int | None:
    candidates = []
    if isinstance(meta, dict):
        candidates.append(meta.get("parsedDate"))
    candidates.append(data.get("date"))
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        match = YEAR_RE.search(candidate)
        if match:
            return int(match.group(1))
    return None


def _creator_text(meta: object, data: dict) -> str:
    if isinstance(meta, dict):
        summary = _clean_text(meta.get("creatorSummary"), 1000)
        if summary:
            return summary

    names: list[str] = []
    creators = data.get("creators")
    if not isinstance(creators, list):
        return ""
    for creator in creators:
        if not isinstance(creator, dict):
            continue
        name = _clean_text(creator.get("name"), 200)
        if not name:
            last = _clean_text(creator.get("lastName"), 200)
            first = _clean_text(creator.get("firstName"), 200)
            name = " ".join(part for part in (last, first) if part)
        if name:
            names.append(name)
        if len(names) >= 20:
            names.append("等")
            break
    return "; ".join(names)[:2000]


def _safe_item_url(value: object) -> str:
    text = _clean_text(value, 2000)
    if not text:
        return ""
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    if parts.scheme in {"http", "https"} and parts.hostname:
        return text
    return ""


def parse_item(raw: object) -> ZoteroItem | None:
    """把一条 Zotero API 条目转成缓存行；无法识别的条目返回 None。"""
    if not isinstance(raw, dict):
        return None
    data = raw.get("data")
    if not isinstance(data, dict):
        return None
    if data.get("deleted") or data.get("parentItem"):
        return None
    item_type = _clean_text(data.get("itemType"), 64)
    if not item_type or item_type in SKIP_ITEM_TYPES:
        return None

    key = str(raw.get("key") or data.get("key") or "").strip().upper()
    if not ITEM_KEY_RE.fullmatch(key):
        return None
    title = _clean_text(data.get("title"), 500)
    if not title:
        return None

    return ZoteroItem(
        item_key=key,
        item_type=item_type,
        title=title,
        creators=_creator_text(raw.get("meta"), data),
        year=_year(raw.get("meta"), data),
        doi=_clean_text(data.get("DOI"), 255),
        url=_safe_item_url(data.get("url")),
    )


def parse_items(raw_items: list[dict]) -> tuple[list[ZoteroItem], int]:
    """解析并去重；返回（缓存行，跳过数）。"""
    parsed: dict[str, ZoteroItem] = {}
    skipped = 0
    for raw in raw_items:
        item = parse_item(raw)
        if item is None or item.item_key in parsed:
            skipped += 1
            continue
        parsed[item.item_key] = item
    return list(parsed.values()), skipped


def cache_ownership(probe_result: ProbeResult | None = None) -> CacheOwnership:
    """判断当前缓存能否展示：Server ID 必须明确且与当前 Zotero 一致。"""
    result = probe_result or probe()
    state = ZoteroCacheState.objects.filter(pk=1).first()
    if state is None:
        return CacheOwnership(
            result,
            None,
            False,
            "尚未建立 Zotero 缓存。请确认 Zotero 已启动并启用 Local API，然后刷新缓存。",
        )
    if not state.server_id:
        return CacheOwnership(
            result,
            state,
            False,
            "缓存没有记录 Zotero Server ID，已隔离；请重新刷新缓存。",
        )
    if result.ok:
        if state.server_id == result.server_id:
            return CacheOwnership(result, state, True)
        return CacheOwnership(
            result,
            state,
            False,
            "Zotero Server ID 与缓存记录不一致，旧缓存已隔离。请刷新缓存后再查看。",
        )
    if result.status in {PROBE_UNREACHABLE, PROBE_DISABLED}:
        return CacheOwnership(
            result,
            state,
            True,
            f"{result.message} 当前显示上次成功同步的缓存。",
        )
    return CacheOwnership(
        result,
        state,
        False,
        f"{result.message} 为避免混用不同资料库，本次不显示旧缓存。",
    )


def sync_cache() -> SyncReport:
    """从 Zotero 读取并整体替换缓存；失败时保留旧缓存。"""
    result = probe()
    if not result.ok:
        raise ZoteroUnavailable(result.message, result.status)

    raw_items, pages, _total = fetch_top_items(result.server_id)
    parsed, skipped = parse_items(raw_items)
    now = timezone.now()
    for item in parsed:
        item.synced_at = now

    with transaction.atomic():
        ZoteroItem.objects.all().delete()
        ZoteroItem.objects.bulk_create(parsed, batch_size=200)
        ZoteroCacheState.objects.update_or_create(
            pk=1,
            defaults={
                "server_id": result.server_id,
                "api_version": result.api_version,
                "synced_at": now,
            },
        )
    return SyncReport(
        created=len(parsed),
        skipped=skipped,
        fetched=len(raw_items),
        pages=pages,
        server_id=result.server_id,
        synced_at=now,
    )

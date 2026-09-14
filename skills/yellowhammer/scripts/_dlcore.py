"""Shared core for the yellowhammer datalab skill.

Deliberately stdlib-only. The `datalab-api` package is a fine library but a poor
fit for the read path an agent actually walks:

  * `get_item()` returns `item["item_data"]`, discarding the `parent_items` /
    `child_items` the server sent.
  * It does not expose `/item-graph`, which is the only complete source of
    relationship edges (see `graph.py` for why that matters).
  * It pins `numpy<2` via `bokeh~=2.4`, purely to deserialize plot JSON we never
    want in a context window, which poisons any modern analysis environment.
  * Its `DatalabClient.__init__` calls `getpass()` when no API key is set, which
    hangs a non-interactive agent indefinitely rather than failing.

So reads are plain `urllib` against a plain JSON REST API. `datalab-api` remains
the documented escape hatch for the handful of genuinely non-trivial operations
(multipart upload, block-type validation); see reference/api.md.
"""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import sys
import time
import urllib.error
from datetime import datetime, timezone
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_URL = "https://demo-api.datalab-org.io"
USER_AGENT = "yellowhammer-skill/0.1 (+https://github.com/datalab-org/yellowhammer)"

# Distinct exit codes so an agent can branch without parsing prose.
EXIT_OK = 0
EXIT_USAGE = 1
EXIT_NOKEY = 2
EXIT_NOTFOUND = 3
EXIT_PERM = 4
EXIT_NET = 5
EXIT_SERVER = 6
EXIT_REFUSED = 7

# Payloads at or below this go to stdout; larger ones spill to a file.
MAX_STDOUT = int(os.environ.get("YH_MAX_STDOUT_BYTES", "12000"))


class DlError(Exception):
    """An error with an exit code and a message aimed at an agent."""

    def __init__(self, message: str, code: int = EXIT_USAGE, hint: str = ""):
        super().__init__(message)
        self.code = code
        self.hint = hint

    def render(self) -> str:
        out = f"dl: {self}"
        if self.hint:
            out += "\n\n" + self.hint
        return out


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------

_ENV_LOADED: Path | None = None


def load_env(explicit: str | None = None) -> Path | None:
    """Populate os.environ from the first .env found.

    Never overrides an already-set variable, so the harness, CI, or an explicit
    `FOO=bar cmd` prefix always wins over the file.
    """
    here = Path(__file__).resolve()
    # An explicitly requested env file is authoritative: if it is named but
    # unreadable we must NOT quietly fall back to another one, or a test that
    # means "run with no credentials" silently picks up the real .env.
    # DATALAB_ENV_FILE=none disables file loading entirely.
    forced = explicit or os.environ.get("DATALAB_ENV_FILE")
    if forced:
        if forced.lower() in ("none", "/dev/null", ""):
            return None
        path = Path(forced).expanduser()
        if not path.is_file():
            raise DlError(
                f"DATALAB_ENV_FILE points at {path}, which is not a readable file",
                EXIT_USAGE,
                "Unset it, point it at a real file, or use DATALAB_ENV_FILE=none "
                "to run with no .env at all.",
            )
        candidates = [path]
    else:
        candidates = [
            Path.cwd() / ".env",
            here.parent.parent.parent.parent / ".env",  # repo root from skills/yellowhammer/scripts/
            Path.home() / ".config" / "yellowhammer" / ".env",
        ]
    for cand in candidates:
        if not cand:
            continue
        path = Path(cand).expanduser()
        if not path.is_file():
            continue
        try:
            mode = path.stat().st_mode
            if mode & 0o077:
                warn(f"{path} is group/world readable; consider chmod 600")
        except OSError:
            pass
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].lstrip()
            key, _, val = line.partition("=")
            key, val = key.strip(), val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            else:
                # Strip a trailing comment only when the value was unquoted.
                val = val.split(" #", 1)[0].rstrip()
            os.environ.setdefault(key, val)
        global _ENV_LOADED
        _ENV_LOADED = path
        return path
    return None


def warn(msg: str) -> None:
    """Diagnostics go to stderr. stdout is pure payload, always."""
    print(f"dl: {msg}", file=sys.stderr)


def install_timeout(seconds: int) -> None:
    """Hard wall-clock kill.

    Belt and braces against anything that blocks on a terminal read: `getpass`
    opens /dev/tty directly, so redirecting stdin from /dev/null does not
    reliably protect a subprocess.
    """
    socket.setdefaulttimeout(seconds)

    def _bail(_signum, _frame):
        raise DlError(
            f"hard timeout after {seconds}s",
            EXIT_NET,
            "This usually means a stalled request or an interactive prompt.\n"
            "Raise it with --timeout, or check network reachability with:\n"
            f"  curl -sS --max-time 10 {DEFAULT_URL}/info",
        )

    if hasattr(signal, "SIGALRM"):
        signal.signal(signal.SIGALRM, _bail)
        signal.alarm(seconds)


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def _retry_after(value: str | None, fallback: float) -> float:
    """Parse Retry-After, which RFC 9110 allows to be delta-seconds OR an
    HTTP-date. Treating it as a float unconditionally turned a retryable
    throttle into an uncaught ValueError."""
    if not value:
        return fallback
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime
        target = parsedate_to_datetime(value)
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return max(0.0, (target - datetime.now(timezone.utc)).total_seconds())
    except Exception:
        return fallback


class _Redirect(urllib.request.HTTPRedirectHandler):
    """Python 3.10's urllib does not follow 308. datalab's collection
    endpoints 308 from /samples to /samples/, so without this every listing
    silently returns a redirect page instead of JSON."""

    def http_error_308(self, req, fp, code, msg, headers):
        return self.http_error_301(req, fp, 301, msg, headers)


def no_key_error(url: str, prefix: str | None) -> DlError:
    """The most common first-run failure. Name the exact file to create --
    agents act well on that and poorly on 'set an environment variable'."""
    tried = []
    if prefix:
        tried.append(f"{prefix.upper()}_DATALAB_API_KEY   (env)")
    tried.append("DATALAB_API_KEY        (env)")
    root = Path(__file__).resolve().parent.parent.parent.parent
    lines = "\n".join(f"    {t:38s} not set" for t in tried)
    env_state = f"loaded, no key in it" if _ENV_LOADED else "not loaded"
    return DlError(
        "no datalab API key found.",
        EXIT_NOKEY,
        f"  Looked for, in order:\n{lines}\n"
        f"    {str(_ENV_LOADED or (root / '.env')):38s} {env_state}\n\n"
        f"  To fix, create {root / '.env'} containing:\n\n"
        f"      DATALAB_API_KEY=your_key_here\n\n"
        f"  Get a key by logging in at the instance UI, then account menu -> 'Get API key'.\n\n"
        f"  Do NOT pass the key on the command line -- it would be recorded in shell\n"
        f"  history and in the agent transcript. Put it in .env (which is gitignored).\n\n"
        f"  Reads that need no key:  dl info --url {url}",
    )


class Client:
    """Minimal authenticated JSON client for the datalab REST API."""

    def __init__(self, url: str | None = None, timeout: int = 60, trace: bool = False):
        url = url or os.environ.get("DATALAB_URL") or DEFAULT_URL
        if not url.startswith("http"):
            url = "https://" + url
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.trace = trace or os.environ.get("YH_TRACE") == "1"
        self._info: dict | None = None
        self._key: str | None = None
        self._opener = urllib.request.build_opener(_Redirect)
        self.n_requests = 0

    # -- instance metadata (unauthenticated) --------------------------------

    INFO_TTL = 3600

    def info(self) -> dict:
        """Instance metadata, cached on disk.

        Every process that talks to datalab needs this (the API key is resolved
        against identifier_prefix), so without a cache a pipeline of three dl
        invocations pays three /info handshakes before doing any real work.
        """
        if self._info is not None:
            return self._info
        cache = workdir(self.url) / "info.json"
        try:
            if cache.is_file() and time.time() - cache.stat().st_mtime < self.INFO_TTL:
                self._info = json.loads(cache.read_text())
                return self._info
        except (OSError, json.JSONDecodeError):
            pass
        self._info = self._json("/info", auth=False)["data"]["attributes"]
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(self._info))
        except OSError:
            pass
        return self._info

    def block_info(self) -> list:
        """Live block-type registry, cached on disk alongside /info."""
        cache = workdir(self.url) / "blocks.json"
        try:
            if cache.is_file() and time.time() - cache.stat().st_mtime < self.INFO_TTL:
                return json.loads(cache.read_text())
        except (OSError, json.JSONDecodeError):
            pass
        data = unwrap_list(self.get("/info/blocks"))
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(data))
        except OSError:
            pass
        return data

    @property
    def prefix(self) -> str | None:
        try:
            return self.info().get("identifier_prefix")
        except DlError:
            return None

    # -- auth ---------------------------------------------------------------

    @property
    def key(self) -> str:
        """Resolve the API key, prefixed variable first.

        datalab probes `<PREFIX>_DATALAB_API_KEY` before `DATALAB_API_KEY`, so
        someone with both set and a stale prefixed one gets confusing 401s. We
        mirror that precedence exactly and report which one won in `whoami`.
        """
        if self._key is None:
            self._key, self._key_source = self._find_key()
        return self._key

    @property
    def key_source(self) -> str:
        self.key
        return self._key_source

    def _find_key(self) -> tuple[str, str]:
        prefix = self.prefix
        names = ([f"{prefix.upper()}_DATALAB_API_KEY"] if prefix else []) + ["DATALAB_API_KEY"]
        for name in names:
            val = os.environ.get(name)
            if val:
                return val.strip().strip("'").strip('"'), name
        raise no_key_error(self.url, prefix)

    # -- requests -----------------------------------------------------------

    def _open(self, path: str, params: dict | None = None, auth: bool = True):
        url = self.url + path
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            if clean:
                url += ("&" if "?" in url else "?") + urllib.parse.urlencode(clean)
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if auth:
            headers["DATALAB-API-KEY"] = self.key
        req = urllib.request.Request(url, headers=headers)

        delay = 1.0
        last: Exception | None = None
        for attempt in range(3):
            self.n_requests += 1
            started = time.time()
            try:
                resp = self._opener.open(req, timeout=self.timeout)
                self._trace(path, resp.status, time.time() - started)
                return resp
            except urllib.error.HTTPError as exc:
                self._trace(path, exc.code, time.time() - started)
                # Retry only what is plausibly transient.
                if exc.code in (429, 502, 503, 504) and attempt < 2:
                    wait = _retry_after(exc.headers.get("Retry-After"), delay)
                    warn(f"{exc.code} on {path}; retrying in {wait:.0f}s")
                    time.sleep(min(wait, self.timeout))
                    delay *= 2
                    last = exc
                    continue
                raise self._http_error(exc, path) from None
            except urllib.error.URLError as exc:
                self._trace(path, "ERR", time.time() - started)
                last = exc
                if attempt < 2:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise DlError(
                    f"cannot reach {self.url}: {exc.reason}",
                    EXIT_NET,
                    "Check the URL and your network. If you are running inside a\n"
                    "sandbox, network access may be disabled -- see\n"
                    "reference/troubleshooting.md.",
                ) from None
        raise DlError(f"request to {path} failed: {last}", EXIT_NET)

    def _http_error(self, exc: urllib.error.HTTPError, path: str) -> DlError:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")[:400]
        except Exception:
            pass
        detail = ""
        try:
            parsed = json.loads(body)
            detail = parsed.get("message") or parsed.get("error") or ""
        except Exception:
            detail = body.strip()
        if exc.code in (401, 403):
            return DlError(
                f"{exc.code} on {path}: not authorised. {detail}",
                EXIT_PERM,
                f"The API key was found (source: {getattr(self, '_key_source', 'unknown')}) but the\n"
                f"server rejected it, or the item belongs to another user.\n"
                f"Verify with:  dl whoami --url {self.url}",
            )
        if exc.code == 404:
            return DlError(f"404 on {path}: not found. {detail}", EXIT_NOTFOUND)
        if exc.code >= 500:
            return DlError(f"{exc.code} from {self.url}: {detail}", EXIT_SERVER)
        return DlError(f"{exc.code} on {path}: {detail}", EXIT_USAGE)

    def _trace(self, path: str, status, elapsed: float) -> None:
        if not self.trace:
            return
        rec = {"path": path, "status": status, "ms": round(elapsed * 1000)}
        try:
            tf = workdir(self.url) / ".trace.jsonl"
            tf.parent.mkdir(parents=True, exist_ok=True)
            with tf.open("a") as fh:
                fh.write(json.dumps(rec) + "\n")
        except OSError:
            pass

    def _json(self, path: str, params: dict | None = None, auth: bool = True):
        with self._open(path, params, auth) as resp:
            raw = resp.read()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            raise DlError(
                f"{path} did not return JSON ({len(raw)} bytes). "
                "If this is an HTML page, the URL is probably a datalab UI rather "
                "than its API.",
                EXIT_SERVER,
            ) from None

    def get(self, path: str, params: dict | None = None):
        return self._json(path, params)

    @staticmethod
    def quote_path(*segments: str) -> str:
        """Build a URL path from raw segments.

        Server-supplied filenames routinely contain spaces, and '#' silently
        truncates a URL -- 'scan#1.dat' would request '/files/ID/scan' and 404.
        """
        return "/" + "/".join(urllib.parse.quote(str(s), safe="") for s in segments)

    def download(self, path: str, dest: Path) -> int:
        """Stream a file to disk. Writes to .part and renames on success so an
        interrupted download never looks like a complete one."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(dest.suffix + ".part")
        total = 0
        with self._open(path) as resp:
            expected = resp.headers.get("Content-Length")
            with part.open("wb") as fh:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
                    total += len(chunk)
        if expected is not None and int(expected) != total:
            part.unlink(missing_ok=True)
            raise DlError(
                f"truncated download: expected {expected} bytes, got {total}", EXIT_NET
            )
        part.replace(dest)
        return total


# --------------------------------------------------------------------------
# Compaction
#
# Descended from process_item_for_chat() in yue-here/yellowhammer
# (branch refactor/langchain-to-pydantic, src/yellowhammer/utils.py).
# The original's core judgement carries forward unchanged: strip bokeh_plot_data
# and b64_encoded_image, flatten blocks_obj to a list, and fold `unit` into
# `quantity` (which removes a key *and* removes a chance to drop the unit).
#
# What changed, and why, now that the consumer has a filesystem rather than a
# prompt slot:
#   1. Files keep `file_id` and `size`. The original reduced files to bare
#      names, which is unactionable -- you cannot GET /files/{id}/{name}
#      without the id, nor tell a 1.4 MB photo from a 700 kB data file.
#   2. `refcode` is kept: it is the stable identifier a human pastes and what
#      GET /items/{refcode} accepts.
#   3. `file_ids` (plural) is mapped as well as `file_id`. xrd is multi_file,
#      so the original lost every reference on multi-file blocks.
#   4. `block_id` is kept -- without it a block cannot be addressed later.
#   5. Chat blocks become a census stub rather than vanishing. An item with
#      five chat blocks previously reported one block, which is an accuracy
#      problem for "summarise this item".
#   6. Empty-value pruning uses an explicit sentinel set. The original's
#      `if v` also dropped 0, 0.0 and False -- and full_percent: 0 means "this
#      bottle is empty", which is a fact worth keeping.
#   7. Consumes the whole /get-item-data response, so parent_items and
#      child_items survive (DatalabClient.get_item drops them).
#   8. Carries _meta so the uncompacted version stays discoverable.
# --------------------------------------------------------------------------

LEVELS = ("summary", "compact", "full", "raw")

_DROP_TOP = (
    "display_order", "creator_ids", "file_ObjectIds", "immutable_id",
    "revision", "revisions", "blocks", "bokeh_plot_data",
)
_DROP_BLOCK = (
    "item_id", "collection_id", "bokeh_plot_data", "b64_encoded_image",
    "computed", "available_models", "system_prompt", "metadata",
)
_TEXT_FIELDS = (
    "description", "synthesis_description", "cell_preparation_description",
    "freeform_comment", "comment",
)
_CONSTITUENT_FIELDS = (
    "synthesis_constituents", "positive_electrode", "negative_electrode", "electrolyte",
)
_EMPTY = (None, [], {}, "")
_TRUNC = 400


def _prune(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in _EMPTY}


def _truncate(text, limit=_TRUNC):
    if not isinstance(text, str) or len(text) <= limit:
        return text
    return text[:limit] + f"... [+{len(text) - limit} chars, use --level full]"


def _ext(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def _constituent(c: dict) -> dict:
    out = dict(c)
    qty, unit = out.pop("quantity", None), out.pop("unit", None)
    if qty is not None:
        out["quantity"] = f"{qty} {unit}".strip() if unit else qty
    item = out.get("item")
    if isinstance(item, dict):
        out["item"] = _prune({k: item.get(k) for k in ("item_id", "name", "chemform", "refcode")})
    return _prune(out)


def _block(block: dict, filenames: dict[str, str], level: str) -> dict:
    btype = block.get("blocktype")
    if btype == "chat" and level != "full":
        msgs = block.get("messages") or []
        return {
            "block_id": block.get("block_id"),
            "blocktype": "chat",
            "n_messages": len(msgs),
            "omitted": "use --level full",
        }
    out = {k: v for k, v in block.items() if k not in _DROP_BLOCK}
    refs = []
    for key in ("file_id", "file_ids"):
        val = out.pop(key, None)
        if isinstance(val, str):
            refs.append(val)
        elif isinstance(val, list):
            refs.extend(x for x in val if isinstance(x, str))
    if refs:
        out["files"] = [filenames.get(r, r) for r in refs]
    errors = out.get("errors")
    if errors:
        out["errors"] = [_truncate(str(e), 200) for e in errors][:5]
    if level != "full":
        for key in _TEXT_FIELDS:
            if key in out:
                out[key] = _truncate(out[key])
    return _prune(out)


def compact_item(raw: dict, level: str = "compact", source_url: str = "") -> dict:
    """Reduce a /get-item-data response for agent consumption.

    `raw` is the full response envelope, not just its item_data.
    """
    if level == "raw":
        return raw
    data = raw.get("item_data", raw)
    if level == "summary":
        rec = summary_record(data)
        rec["_meta"] = {"level": "summary", "source_url": source_url}
        return rec

    filenames = {
        str(f["immutable_id"]): f["name"]
        for f in (data.get("files") or [])
        if isinstance(f, dict) and f.get("immutable_id") and f.get("name")
    }

    out = {k: v for k, v in data.items() if k not in _DROP_TOP}

    blocks_obj = out.pop("blocks_obj", None) or {}
    blocks = []
    for block_id, block in blocks_obj.items():
        block = dict(block)
        block.setdefault("block_id", block_id)
        blocks.append(_block(block, filenames, level))
    if blocks:
        out["blocks"] = blocks

    if data.get("files"):
        out["files"] = [
            _prune({
                "name": f.get("name"),
                "ext": _ext(f.get("name") or ""),
                "size": f.get("size"),
                "file_id": f.get("immutable_id"),
            })
            for f in data["files"]
            if isinstance(f, dict)
        ]

    if data.get("relationships"):
        out["relationships"] = [
            _prune({k: r.get(k) for k in ("item_id", "type", "relation", "refcode", "description")})
            for r in data["relationships"]
            if isinstance(r, dict)
        ]

    if data.get("creators"):
        out["creators"] = [
            c.get("display_name") for c in data["creators"]
            if isinstance(c, dict) and c.get("display_name")
        ]

    if data.get("collections"):
        out["collections"] = [
            c.get("collection_id") if isinstance(c, dict) else c
            for c in data["collections"]
        ]

    for key in _CONSTITUENT_FIELDS:
        if isinstance(out.get(key), list):
            out[key] = [_constituent(c) for c in out[key] if isinstance(c, dict)]

    if level != "full":
        for key in _TEXT_FIELDS:
            if key in out:
                out[key] = _truncate(out[key])

    # The server sends these alongside item_data and DatalabClient drops them.
    # They are worth keeping but are NOT a complete edge list: they reflect only
    # synthesis_constituents-derived links, so is_part_of edges (a cell to its
    # electrodes) are missing entirely. Use `dl graph`, which reads /item-graph.
    for key in ("parent_items", "child_items"):
        if raw.get(key):
            out[key] = raw[key]
    if "parent_items" in out or "child_items" in out:
        out["_relations_incomplete"] = "partial; use `dl graph ITEM_ID` for all edges"

    out = _prune(out)
    out["_meta"] = _prune({
        "level": level,
        "source_url": source_url,
        "item_id": data.get("item_id"),
    })
    return out


_SUMMARY_KEYS = (
    "item_id", "collection_id", "type", "name", "chemform", "date", "refcode", "barcode",
    "supplier", "location", "chemical_purity", "cell_format",
    "characteristic_chemical_formula", "last_modified",
)


def summary_record(item: dict) -> dict:
    """One flat, all-scalar record per item, for listings. ~45-70 tokens."""
    out = {k: item.get(k) for k in _SUMMARY_KEYS if item.get(k) not in _EMPTY}
    blocks = item.get("blocks_obj") or {}
    btypes = sorted({b.get("blocktype") for b in blocks.values() if isinstance(b, dict)} - {None})
    if not btypes and isinstance(item.get("blocks"), list):
        btypes = sorted({b.get("blocktype") for b in item["blocks"] if isinstance(b, dict)} - {None})
    files = item.get("files") or []
    out["nblocks"] = item.get("nblocks", len(blocks) or len(item.get("blocks") or []))
    out["nfiles"] = item.get("nfiles", len(files))
    if btypes:
        out["blocktypes"] = btypes
    creators = item.get("creators") or []
    names = [c.get("display_name") for c in creators if isinstance(c, dict) and c.get("display_name")]
    if names:
        out["creators"] = names
    colls = item.get("collections") or []
    cids = [c.get("collection_id") if isinstance(c, dict) else c for c in colls]
    if cids:
        out["collections"] = cids
    return out


# --------------------------------------------------------------------------
# Cache and output
# --------------------------------------------------------------------------

def workdir(url: str) -> Path:
    """Per-instance cache root. Keyed by host so switching instances (demo vs
    a group's production deployment) can never mix caches."""
    root = os.environ.get("YH_WORKDIR")
    base = Path(root) if root else Path.cwd() / ".datalab"
    host = urllib.parse.urlparse(url if url.startswith("http") else "https://" + url).netloc
    return base / (host or "unknown")


def emit(payload: bytes, suggested: Path, out: str | None = None,
         force_stdout: bool = False, sample_lines: int = 3) -> None:
    """Print if small, spill to a file if not.

    An agent can never be surprise-flooded: anything over MAX_STDOUT is written
    to disk and it gets back a path plus the first few records, which is enough
    to know the shape without reading the whole thing.
    """
    if out:
        dest = Path(out)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
        print(f"[{len(payload)} bytes -> {dest}]")
        return
    if force_stdout or len(payload) <= MAX_STDOUT:
        sys.stdout.buffer.write(payload)
        if payload and not payload.endswith(b"\n"):
            sys.stdout.write("\n")
        return
    suggested.parent.mkdir(parents=True, exist_ok=True)
    suggested.write_bytes(payload)
    head = b"\n".join(payload.split(b"\n")[:sample_lines]).decode("utf-8", "replace")
    print(
        f"[{len(payload)} bytes -> {suggested}]\n"
        f"Too large for stdout. Filter it rather than reading it whole, e.g.\n"
        f"  jq -c 'select(.nfiles > 0)' {suggested}\n"
        f"  rg 'PATTERN' {suggested}\n"
        f"First {sample_lines} records:\n{head}"
    )


def dumps_jsonl(records) -> bytes:
    """Lists are JSONL, not a JSON array: line-oriented so rg works, streamable
    through jq, head-safe (20 lines is 20 valid records, not a syntax error),
    and countable with wc -l."""
    return b"".join(
        json.dumps(r, separators=(",", ":"), default=str).encode() + b"\n" for r in records
    )


def dumps_json(obj) -> bytes:
    """Singletons are pretty-printed: ~10% more tokens, materially better
    accuracy when the model references a nested path."""
    return json.dumps(obj, indent=2, default=str).encode()


def run(main_fn) -> None:
    """Uniform error handling and exit codes for every dl entrypoint."""
    try:
        sys.exit(main_fn() or EXIT_OK)
    except DlError as exc:
        print(exc.render(), file=sys.stderr)
        sys.exit(exc.code)
    except BrokenPipeError:
        os._exit(EXIT_OK)  # e.g. piped into `head`
    except KeyboardInterrupt:
        print("dl: interrupted", file=sys.stderr)
        sys.exit(130)


def add_common_args(parser) -> None:
    parser.add_argument("--url", help="datalab instance URL (default: $DATALAB_URL)")
    parser.add_argument("--timeout", type=int, default=60, help="hard wall-clock limit, seconds")
    parser.add_argument("-o", "--out", help="write payload to this path instead of stdout")
    parser.add_argument("--stdout", action="store_true", dest="force_stdout",
                        help="print even if large (bypasses the auto-spill rule)")
    parser.add_argument("--trace", action="store_true", help="log every HTTP request to .trace.jsonl")


# --------------------------------------------------------------------------
# Item types
# --------------------------------------------------------------------------

# Maps a friendly type name to its listing endpoint. Verified against the demo
# instance: cells are served by /samples/ (they are samples with a cell schema).
TYPE_ENDPOINTS = {
    "samples": "/samples/",
    "cells": "/samples/",
    "starting_materials": "/starting-materials/",
    "starting-materials": "/starting-materials/",
    "equipment": "/equipment/",
    "collections": "/collections",  # note: no trailing slash, unlike the others
}
DEFAULT_TYPES = ("samples", "starting_materials", "equipment")


def unwrap_list(payload) -> list:
    """Pull the list out of a datalab listing response.

    The envelope is not consistent: /samples/ returns {"samples": [...]},
    while /starting-materials/ and /equipment/ return {"items": [...]}.
    """
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("items", "samples", "collections", "data"):
            if isinstance(payload.get(key), list):
                return payload[key]
        for key, val in payload.items():
            if key != "status" and isinstance(val, list):
                return val
    return []

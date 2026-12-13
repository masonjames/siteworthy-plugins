"""Cross-platform Relay HTTPS MCP stdio bridge and multi-site selector.

Pure Python 3 standard library implementation designed to run under
`python3 -I -B` on macOS, Linux, and Windows.

Security properties:
- Strict `relay-profile-v1` JSON schema (no unknown or duplicate keys, 8 KiB
  cap, POSIX private permissions, `O_NOFOLLOW` regular files).
- Bearer token sourced exclusively from `token_file` or
  `SITEWORTHY_RELAY_TOKEN`, never from CLI arguments.
- Hardened HTTPS transport: TLS 1.2+ with hostname verification, all 3xx
  redirects refused fail-closed, 1 MiB response cap, 15 s default timeout,
  and HTTP 401/403 mapped to a fixed Yard consent renewal message.
- Closed read-only MCP stdio bridge admitting only `initialize`,
  `notifications/initialized`, `tools/list`, and `tools/call` for the closed
  read-only Siteworthy tool allowlist, refusing all other methods, tools,
  arguments, or oversized lines locally before making any HTTP call.
"""

from __future__ import annotations

from dataclasses import dataclass
import errno
import io
import json
import os
import re
import ssl
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request

PROFILE_VERSION = "relay-profile-v1"
MCP_PROTOCOL_VERSION = "2025-06-18"

MAX_PROFILE_BYTES = 8 * 1024
MAX_TOKEN_BYTES = 4 * 1024
MCP_MAX_BODY_BYTES = 16 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 15.0

AUTH_REQUIRED_MESSAGE = (
    "Authorization required: renew site consent in Siteworthy Yard."
)

SITE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
ID_VALUE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
SITE_LABEL_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9 ._-]{0,62}[A-Za-z0-9._-])?$"
)
HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
TOKEN_VALUE_RE = re.compile(r"^[!-~]{1,4096}$")
CURSOR_VALUE_RE = re.compile(r"^[!-~]{1,256}$")
JWT_SHAPE_RE = re.compile(
    r"^eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}$"
)

PROFILE_REQUIRED_KEYS = frozenset(
    {"version", "relay_url", "agency_id", "installation_id", "site_id"}
)
PROFILE_OPTIONAL_KEYS = frozenset({"site_label", "token_file"})
PROFILE_ALLOWED_KEYS = PROFILE_REQUIRED_KEYS | PROFILE_OPTIONAL_KEYS

ALLOWED_MCP_METHODS = frozenset(
    {"initialize", "notifications/initialized", "tools/list", "tools/call"}
)
ARGUMENT_FREE_TOOLS = (
    "server_overview",
    "container_list",
    "image_list",
    "volume_list",
    "network_list",
    "dokploy_projects",
    "inventory_freshness",
    "host_packages",
    "care_status",
    "selected_operation",
)
READ_ONLY_TOOLS = ARGUMENT_FREE_TOOLS + ("care_events",)
ARGUMENT_FREE_TOOL_SET = frozenset(ARGUMENT_FREE_TOOLS)
READ_ONLY_TOOL_SET = frozenset(READ_ONLY_TOOLS)

SECRET_FLAG_PREFIXES = (
    "--token",
    "-t",
    "--bearer",
    "--auth",
    "--authorization",
    "--secret",
    "--api-key",
    "--apikey",
    "--password",
)

JSONRPC_PARSE_ERROR = -32700
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602
JSONRPC_AUTH_REQUIRED = -32001
JSONRPC_REDIRECT_REFUSED = -32002
JSONRPC_RESPONSE_TOO_LARGE = -32003
JSONRPC_UNREACHABLE = -32004
JSONRPC_RELAY_ERROR = -32005


class BridgeError(Exception):
    """Base error carrying a closed, leak-free diagnostic reason code."""

    def __init__(self, reason: str, message: str | None = None):
        super().__init__(message or reason)
        self.reason = reason
        self.diagnostic = message or reason


class ProfileError(BridgeError):
    """Raised when a relay profile or site selector is invalid or unsafe."""


class TokenError(BridgeError):
    """Raised when a bearer token is missing, invalid, or unsafe."""


class RelayTransportError(BridgeError):
    """Base error for HTTPS relay transport failures."""


class AuthRequiredError(RelayTransportError):
    """Raised when the relay refuses authorization (HTTP 401/403)."""

    def __init__(self) -> None:
        super().__init__("auth-required", AUTH_REQUIRED_MESSAGE)


class RedirectRefusedError(RelayTransportError):
    """Raised when the relay responds with any 3xx redirect."""

    def __init__(self) -> None:
        super().__init__(
            "redirect-refused",
            "Relay request refused: redirects are not permitted.",
        )


class ResponseTooLargeError(RelayTransportError):
    """Raised when a relay response body exceeds MAX_RESPONSE_BYTES."""

    def __init__(self) -> None:
        super().__init__(
            "response-too-large",
            "Relay response refused: response exceeds size limit.",
        )


class RelayUnreachableError(RelayTransportError):
    """Raised on network, TLS, DNS, or timeout failures."""

    def __init__(self) -> None:
        super().__init__("unreachable", "Relay unreachable.")


class RelayProtocolError(RelayTransportError):
    """Raised on unexpected HTTP status or invalid JSON-RPC response."""

    def __init__(self, reason: str = "relay-error") -> None:
        super().__init__(reason, "Relay request failed.")


@dataclass(frozen=True)
class RelayProfile:
    version: str
    relay_url: str
    agency_id: str
    installation_id: str
    site_id: str
    site_label: str | None = None
    token_file: str | None = None
    name: str | None = None


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate-key")
        result[key] = value
    return result


def _refuse_constant(_value: str) -> None:
    raise ValueError("non-standard-constant")


def parse_strict_json(raw: bytes) -> object:
    """Decode strict UTF-8 JSON refusing duplicate keys and NaN/Infinity."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("invalid-utf8") from exc
    return json.loads(
        text,
        object_pairs_hook=_unique_object,
        parse_constant=_refuse_constant,
    )


def validate_site_name(name: object) -> str:
    if type(name) is not str or not SITE_NAME_RE.fullmatch(name):
        raise ProfileError("invalid-site-name", "invalid site name")
    return name


def validate_relay_url(value: object) -> str:
    if type(value) is not str or not value or len(value) > 2048:
        raise ProfileError("invalid-relay-url", "invalid relay_url")
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in value):
        raise ProfileError("invalid-relay-url", "invalid relay_url")
    if not value.startswith("https://") or "?" in value or "#" in value:
        raise ProfileError("invalid-relay-url", "invalid relay_url")
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError as exc:
        raise ProfileError("invalid-relay-url", "invalid relay_url") from exc
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or "@" in parsed.netloc
        or parsed.query != ""
        or parsed.fragment != ""
        or parsed.path != "/mcp"
    ):
        raise ProfileError("invalid-relay-url", "invalid relay_url")
    hostname = parsed.hostname
    if not hostname or len(hostname) > 253 or "." not in hostname:
        raise ProfileError("invalid-relay-url", "invalid relay_url")
    labels = hostname.split(".")
    if labels[-1].isdigit() or not all(HOST_LABEL_RE.fullmatch(lbl) for lbl in labels):
        raise ProfileError("invalid-relay-url", "invalid relay_url")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ProfileError("invalid-relay-url", "invalid relay_url") from exc
    if port is not None:
        if not (1 <= port <= 65535) or port == 443:
            raise ProfileError("invalid-relay-url", "invalid relay_url")
        canonical = f"https://{hostname}:{port}/mcp"
    else:
        canonical = f"https://{hostname}/mcp"
    if value != canonical:
        raise ProfileError("invalid-relay-url", "invalid relay_url")
    return canonical


def validate_profile_data(data: object, *, name: str | None = None) -> RelayProfile:
    if type(data) is not dict:
        raise ProfileError("invalid-profile", "relay profile must be a JSON object")
    keys = set(data.keys())
    unknown = keys - PROFILE_ALLOWED_KEYS
    if unknown:
        raise ProfileError("unknown-profile-key", "relay profile contains unknown keys")
    missing = PROFILE_REQUIRED_KEYS - keys
    if missing:
        raise ProfileError("missing-profile-key", "relay profile is missing required keys")

    version = data["version"]
    if type(version) is not str or version != PROFILE_VERSION:
        raise ProfileError("invalid-profile-version", "unsupported relay profile version")

    relay_url = validate_relay_url(data["relay_url"])

    validated_ids: dict[str, str] = {}
    for field in ("agency_id", "installation_id", "site_id"):
        val = data[field]
        if type(val) is not str or not ID_VALUE_RE.fullmatch(val):
            raise ProfileError(f"invalid-{field}", f"invalid {field}")
        validated_ids[field] = val

    site_label: str | None = None
    if "site_label" in data:
        val = data["site_label"]
        if type(val) is not str or not SITE_LABEL_RE.fullmatch(val):
            raise ProfileError("invalid-site-label", "invalid site_label")
        site_label = val

    token_file: str | None = None
    if "token_file" in data:
        val = data["token_file"]
        if (
            type(val) is not str
            or not val
            or len(val) > 4096
            or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in val)
            or not os.path.isabs(val)
        ):
            raise ProfileError("invalid-token-file", "token_file must be an absolute path")
        token_file = val

    validated_name = validate_site_name(name) if name is not None else None
    return RelayProfile(
        version=version,
        relay_url=relay_url,
        agency_id=validated_ids["agency_id"],
        installation_id=validated_ids["installation_id"],
        site_id=validated_ids["site_id"],
        site_label=site_label,
        token_file=token_file,
        name=validated_name,
    )


def default_relay_dir(env: dict[str, str] | None = None) -> str:
    """Return `~/.config/siteworthy/relay` across macOS, Linux, and Windows."""
    source_env = os.environ if env is None else env
    if os.name == "nt":
        home = source_env.get("USERPROFILE") or source_env.get("HOME") or ""
    else:
        home = source_env.get("HOME") or ""
    if not home or not os.path.isabs(home):
        raise ProfileError("invalid-home", "home directory is not an absolute path")
    return os.path.join(home, ".config", "siteworthy", "relay")


def _check_windows_non_symlink(path: str, error_cls: type[BridgeError]) -> None:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise error_cls("file-not-found", "required file does not exist") from None
    except OSError:
        raise error_cls("unreadable-file", "cannot inspect file") from None
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    file_attrs = getattr(info, "st_file_attributes", 0)
    if stat.S_ISLNK(info.st_mode) or (file_attrs & reparse_flag):
        raise error_cls("symlink-refused", "symlinks are refused")
    if not stat.S_ISREG(info.st_mode):
        raise error_cls("non-regular-file", "must be a regular file")


def read_private_file(
    path: str,
    *,
    max_bytes: int,
    dir_fd: int | None = None,
    strict_token_mode: bool = False,
    error_cls: type[BridgeError] = ProfileError,
) -> bytes:
    """Read a bounded regular private file without following symlinks."""
    if os.name == "posix":
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        if hasattr(os, "O_NONBLOCK"):
            flags |= os.O_NONBLOCK
        try:
            fd = os.open(path, flags, dir_fd=dir_fd)
        except FileNotFoundError:
            raise error_cls("file-not-found", "required file does not exist") from None
        except OSError as exc:
            if exc.errno in (errno.ELOOP, getattr(errno, "EMLINK", -1)):
                raise error_cls("symlink-refused", "symlinks are refused") from None
            raise error_cls("unreadable-file", "cannot open private file") from None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise error_cls("non-regular-file", "must be a regular file")
            if info.st_uid != os.getuid():
                raise error_cls("unsafe-owner", "file must be owned by current user")
            mode = stat.S_IMODE(info.st_mode)
            if strict_token_mode:
                if mode not in (0o600, 0o400):
                    raise error_cls(
                        "unsafe-permissions",
                        "token file must have mode 0600 or 0400",
                    )
            elif (mode & 0o077) != 0:
                raise error_cls(
                    "unsafe-permissions",
                    "file must not be group or world accessible",
                )
            with os.fdopen(fd, "rb") as handle:
                fd = -1
                raw = handle.read(max_bytes + 1)
        except BridgeError:
            if fd >= 0:
                os.close(fd)
            raise
        except OSError:
            if fd >= 0:
                os.close(fd)
            raise error_cls("unreadable-file", "cannot read private file") from None
    else:
        _check_windows_non_symlink(path, error_cls)
        try:
            with open(path, "rb") as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise error_cls("non-regular-file", "must be a regular file")
                raw = handle.read(max_bytes + 1)
        except BridgeError:
            raise
        except OSError:
            raise error_cls("unreadable-file", "cannot read private file") from None

    if len(raw) > max_bytes:
        raise error_cls("file-too-large", "file exceeds maximum allowed size")
    return raw


def _open_relay_dir_posix(relay_dir: str) -> int:
    flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        dir_fd = os.open(relay_dir, flags)
    except FileNotFoundError:
        raise ProfileError("relay-dir-missing", "relay profile directory does not exist") from None
    except OSError as exc:
        if exc.errno in (errno.ELOOP, getattr(errno, "EMLINK", -1)):
            raise ProfileError("symlink-refused", "relay profile directory cannot be a symlink") from None
        raise ProfileError("unsafe-relay-dir", "cannot open relay profile directory") from None
    try:
        info = os.fstat(dir_fd)
    except OSError:
        os.close(dir_fd)
        raise ProfileError("unsafe-relay-dir", "cannot inspect relay profile directory") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or (stat.S_IMODE(info.st_mode) & 0o022) != 0:
        os.close(dir_fd)
        raise ProfileError("unsafe-relay-dir", "relay profile directory is unsafe")
    return dir_fd


def load_profile_file(path: str, *, name: str | None = None) -> RelayProfile:
    """Load and validate an explicit relay profile file path."""
    if not path or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in path):
        raise ProfileError("invalid-profile-path", "invalid profile path")
    raw = read_private_file(path, max_bytes=MAX_PROFILE_BYTES, error_cls=ProfileError)
    try:
        data = parse_strict_json(raw)
    except ValueError as exc:
        raise ProfileError("invalid-json", "relay profile is not valid strict JSON") from exc
    return validate_profile_data(data, name=name)


def load_named_profile(name: str, *, relay_dir: str) -> RelayProfile:
    """Load and validate `<relay_dir>/<name>.json` safely."""
    validated_name = validate_site_name(name)
    filename = validated_name + ".json"
    if os.name == "posix":
        dir_fd = _open_relay_dir_posix(relay_dir)
        try:
            raw = read_private_file(
                filename,
                max_bytes=MAX_PROFILE_BYTES,
                dir_fd=dir_fd,
                error_cls=ProfileError,
            )
        finally:
            os.close(dir_fd)
    else:
        if os.path.islink(relay_dir):
            raise ProfileError("symlink-refused", "relay profile directory cannot be a symlink")
        if not os.path.isdir(relay_dir):
            raise ProfileError("relay-dir-missing", "relay profile directory does not exist")
        raw = read_private_file(
            os.path.join(relay_dir, filename),
            max_bytes=MAX_PROFILE_BYTES,
            error_cls=ProfileError,
        )
    try:
        data = parse_strict_json(raw)
    except ValueError as exc:
        raise ProfileError("invalid-json", "relay profile is not valid strict JSON") from exc
    return validate_profile_data(data, name=validated_name)


def load_current_site_name(*, relay_dir: str) -> str:
    """Read optional `current` site selector file from relay_dir."""
    if os.name == "posix":
        dir_fd = _open_relay_dir_posix(relay_dir)
        try:
            raw = read_private_file(
                "current",
                max_bytes=128,
                dir_fd=dir_fd,
                error_cls=ProfileError,
            )
        finally:
            os.close(dir_fd)
    else:
        if os.path.islink(relay_dir):
            raise ProfileError("symlink-refused", "relay profile directory cannot be a symlink")
        raw = read_private_file(
            os.path.join(relay_dir, "current"),
            max_bytes=128,
            error_cls=ProfileError,
        )
    try:
        text = raw.decode("ascii").strip()
    except UnicodeDecodeError as exc:
        raise ProfileError("invalid-site-name", "invalid current site name") from exc
    return validate_site_name(text)


def list_site_profiles(relay_dir: str) -> list[tuple[str | None, RelayProfile | None, str | None]]:
    """Return deterministically sorted `(name, profile, error_reason)` entries."""
    if os.name == "posix":
        try:
            dir_fd = _open_relay_dir_posix(relay_dir)
        except ProfileError as exc:
            if exc.reason == "relay-dir-missing":
                return []
            raise
        try:
            entries = sorted(os.listdir(dir_fd))
            results: list[tuple[str | None, RelayProfile | None, str | None]] = []
            for entry in entries:
                if not entry.endswith(".json"):
                    continue
                stem = entry[:-5]
                if not SITE_NAME_RE.fullmatch(stem):
                    results.append((None, None, "invalid-site-name"))
                    continue
                try:
                    raw = read_private_file(
                        entry,
                        max_bytes=MAX_PROFILE_BYTES,
                        dir_fd=dir_fd,
                        error_cls=ProfileError,
                    )
                    data = parse_strict_json(raw)
                    profile = validate_profile_data(data, name=stem)
                    results.append((stem, profile, None))
                except ProfileError as exc:
                    results.append((stem, None, exc.reason))
                except ValueError:
                    results.append((stem, None, "invalid-json"))
            return results
        finally:
            os.close(dir_fd)

    if not os.path.exists(relay_dir):
        return []
    if os.path.islink(relay_dir) or not os.path.isdir(relay_dir):
        raise ProfileError("unsafe-relay-dir", "relay profile directory is unsafe")
    entries = sorted(os.listdir(relay_dir))
    results = []
    for entry in entries:
        if not entry.endswith(".json"):
            continue
        stem = entry[:-5]
        if not SITE_NAME_RE.fullmatch(stem):
            results.append((None, None, "invalid-site-name"))
            continue
        try:
            profile = load_profile_file(os.path.join(relay_dir, entry), name=stem)
            results.append((stem, profile, None))
        except ProfileError as exc:
            results.append((stem, None, exc.reason))
    return results


def resolve_bearer_token(
    profile: RelayProfile,
    env: dict[str, str] | None = None,
) -> str:
    """Resolve Bearer token exclusively from profile.token_file or env var."""
    source_env = os.environ if env is None else env
    raw_token: str
    if profile.token_file is not None:
        raw_bytes = read_private_file(
            profile.token_file,
            max_bytes=MAX_TOKEN_BYTES,
            strict_token_mode=True,
            error_cls=TokenError,
        )
        try:
            raw_token = raw_bytes.decode("ascii")
        except UnicodeDecodeError as exc:
            raise TokenError("invalid-token", "bearer token contains non-ASCII bytes") from exc
        if raw_token.endswith("\r\n"):
            raw_token = raw_token[:-2]
        elif raw_token.endswith("\n"):
            raw_token = raw_token[:-1]
    else:
        env_value = source_env.get("SITEWORTHY_RELAY_TOKEN")
        if env_value is None or env_value == "":
            raise TokenError(
                "missing-token",
                "missing bearer token: configure token_file or SITEWORTHY_RELAY_TOKEN",
            )
        raw_token = env_value

    if not TOKEN_VALUE_RE.fullmatch(raw_token):
        raise TokenError("invalid-token", "bearer token has invalid format")
    return raw_token


def build_ssl_context() -> ssl.SSLContext:
    """Build hardened TLS 1.2+ context with hostname & certificate checks."""
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail-closed redirect handler refusing every 3xx redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if fp is not None:
            try:
                fp.close()
            except Exception:
                pass
        raise RedirectRefusedError()

    def http_error_301(self, req, fp, code, msg, headers):
        if fp is not None:
            try:
                fp.close()
            except Exception:
                pass
        raise RedirectRefusedError()

    http_error_300 = http_error_301
    http_error_302 = http_error_301
    http_error_303 = http_error_301
    http_error_304 = http_error_301
    http_error_305 = http_error_301
    http_error_306 = http_error_301
    http_error_307 = http_error_301
    http_error_308 = http_error_301


def build_https_opener(ssl_context: ssl.SSLContext | None = None) -> urllib.request.OpenerDirector:
    """Build an HTTPS-only OpenerDirector that refuses all 3xx redirects."""
    ctx = build_ssl_context() if ssl_context is None else ssl_context
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.ProxyHandler())
    opener.add_handler(urllib.request.HTTPSHandler(context=ctx))
    opener.add_handler(NoRedirectHandler())
    opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
    opener.add_handler(urllib.request.HTTPErrorProcessor())
    return opener


class RelayTransport:
    """Hardened HTTPS JSON-RPC transport to a validated Relay endpoint."""

    def __init__(
        self,
        relay_url: str,
        token: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        opener=None,
        ssl_context: ssl.SSLContext | None = None,
    ):
        self.relay_url = validate_relay_url(relay_url)
        if not TOKEN_VALUE_RE.fullmatch(token):
            raise TokenError("invalid-token", "bearer token has invalid format")
        self._token = token
        self.timeout = float(timeout)
        self._opener = build_https_opener(ssl_context) if opener is None else opener

    def post_json(self, payload: dict[str, object], *, expect_body: bool = True) -> dict[str, object] | None:
        encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        if len(encoded) > MCP_MAX_BODY_BYTES:
            raise RelayProtocolError("request-too-large")
        request = urllib.request.Request(
            self.relay_url,
            data=encoded,
            method="POST",
            headers={
                "Authorization": "Bearer " + self._token,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "siteworthy-relay-bridge/1",
            },
        )
        try:
            response = self._opener.open(request, timeout=self.timeout)
        except RedirectRefusedError:
            raise
        except urllib.error.HTTPError as exc:
            status = getattr(exc, "code", 0)
            try:
                exc.close()
            except Exception:
                pass
            if status in (401, 403):
                raise AuthRequiredError() from None
            if 300 <= status < 400:
                raise RedirectRefusedError() from None
            raise RelayProtocolError("http-error") from None
        except (urllib.error.URLError, TimeoutError, OSError, ssl.SSLError):
            raise RelayUnreachableError() from None

        try:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            if status in (401, 403):
                raise AuthRequiredError()
            if isinstance(status, int) and 300 <= status < 400:
                raise RedirectRefusedError()
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        except RelayTransportError:
            raise
        except (TimeoutError, OSError, ssl.SSLError):
            raise RelayUnreachableError() from None
        finally:
            try:
                response.close()
            except Exception:
                pass

        if len(raw) > MAX_RESPONSE_BYTES:
            raise ResponseTooLargeError()
        if not expect_body and status == 202 and raw == b"":
            return None
        if status != 200:
            raise RelayProtocolError("http-error")
        if not expect_body and raw == b"":
            return None
        try:
            parsed = parse_strict_json(raw)
        except ValueError:
            raise RelayProtocolError("invalid-response-json") from None
        if type(parsed) is not dict:
            raise RelayProtocolError("invalid-response-json")
        return parsed


def _is_valid_rpc_id(value: object) -> bool:
    if type(value) is str:
        return 1 <= len(value) <= 256
    if type(value) is int:
        return -(2**53 - 1) <= value <= (2**53 - 1)
    return False


def _rpc_error(ident: object, code: int, message: str) -> dict[str, object]:
    safe_id = ident if _is_valid_rpc_id(ident) else None
    return {
        "jsonrpc": "2.0",
        "id": safe_id,
        "error": {"code": code, "message": message},
    }


def validate_mcp_request(
    message: object,
) -> tuple[dict[str, object] | None, dict[str, object] | None]:
    """Validate an incoming MCP JSON-RPC 2.0 request locally.

    Returns `(forward_payload, local_error_response)`. Exactly one is non-None.
    """
    if type(message) is not dict:
        return None, _rpc_error(None, JSONRPC_INVALID_REQUEST, "Invalid Request")
    if not set(message.keys()).issubset({"jsonrpc", "id", "method", "params"}):
        return None, _rpc_error(
            message.get("id"), JSONRPC_INVALID_REQUEST, "Invalid Request"
        )
    if message.get("jsonrpc") != "2.0" or type(message.get("method")) is not str:
        return None, _rpc_error(
            message.get("id"), JSONRPC_INVALID_REQUEST, "Invalid Request"
        )

    method = message["method"]
    has_id = "id" in message
    ident = message.get("id")

    if has_id and not _is_valid_rpc_id(ident):
        return None, _rpc_error(None, JSONRPC_INVALID_REQUEST, "Invalid Request")

    if method == "notifications/initialized":
        if has_id:
            return None, _rpc_error(
                ident, JSONRPC_INVALID_REQUEST, "Invalid Request"
            )
        if "params" in message:
            params = message["params"]
            if type(params) is not dict or len(params) != 0:
                return None, _rpc_error(
                    None, JSONRPC_INVALID_PARAMS, "Invalid params"
                )
        return {"jsonrpc": "2.0", "method": "notifications/initialized"}, None

    if not has_id:
        return None, _rpc_error(None, JSONRPC_INVALID_REQUEST, "Invalid Request")

    if method not in ALLOWED_MCP_METHODS:
        return None, _rpc_error(
            ident, JSONRPC_METHOD_NOT_FOUND, "Method not found"
        )

    if method == "initialize":
        params = message.get("params")
        if params is not None and type(params) is not dict:
            return None, _rpc_error(
                ident, JSONRPC_INVALID_PARAMS, "Invalid params"
            )
        forward: dict[str, object] = {
            "jsonrpc": "2.0",
            "id": ident,
            "method": "initialize",
        }
        if params is not None:
            forward["params"] = params
        return forward, None

    if method == "tools/list":
        if "params" in message:
            params = message["params"]
            if type(params) is not dict or not set(params.keys()).issubset({"_meta"}):
                return None, _rpc_error(
                    ident, JSONRPC_INVALID_PARAMS, "Invalid params"
                )
            if "_meta" in params and type(params["_meta"]) is not dict:
                return None, _rpc_error(
                    ident, JSONRPC_INVALID_PARAMS, "Invalid params"
                )
        return {"jsonrpc": "2.0", "id": ident, "method": "tools/list"}, None

    # method == "tools/call"
    params = message.get("params")
    if type(params) is not dict:
        return None, _rpc_error(
            ident, JSONRPC_INVALID_PARAMS, "Invalid tool or arguments"
        )
    if (
        not set(params.keys()).issubset({"name", "arguments", "_meta"})
        or "name" not in params
    ):
        return None, _rpc_error(
            ident, JSONRPC_INVALID_PARAMS, "Invalid tool or arguments"
        )
    if "_meta" in params and type(params["_meta"]) is not dict:
        return None, _rpc_error(
            ident, JSONRPC_INVALID_PARAMS, "Invalid tool or arguments"
        )
    tool_name = params["name"]
    if type(tool_name) is not str or tool_name not in READ_ONLY_TOOL_SET:
        return None, _rpc_error(
            ident, JSONRPC_INVALID_PARAMS, "Tool not allowed"
        )
    arguments = params.get("arguments", {})
    if type(arguments) is not dict:
        return None, _rpc_error(
            ident, JSONRPC_INVALID_PARAMS, "Invalid tool arguments"
        )
    if tool_name in ARGUMENT_FREE_TOOL_SET:
        if len(arguments) != 0:
            return None, _rpc_error(
                ident, JSONRPC_INVALID_PARAMS, "Invalid tool arguments"
            )
        clean_args: dict[str, object] = {}
    else:
        # care_events: {} or {"cursor": <bounded opaque string>}
        if len(arguments) == 0:
            clean_args = {}
        elif set(arguments.keys()) == {"cursor"}:
            cursor = arguments["cursor"]
            if type(cursor) is not str or not CURSOR_VALUE_RE.fullmatch(cursor):
                return None, _rpc_error(
                    ident, JSONRPC_INVALID_PARAMS, "Invalid cursor argument"
                )
            clean_args = {"cursor": cursor}
        else:
            return None, _rpc_error(
                ident, JSONRPC_INVALID_PARAMS, "Invalid tool arguments"
            )

    return (
        {
            "jsonrpc": "2.0",
            "id": ident,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": clean_args},
        },
        None,
    )


def _is_mcp_auth_challenge_result(response: dict[str, object]) -> bool:
    result = response.get("result")
    if type(result) is not dict or result.get("isError") is not True:
        return False
    meta = result.get("_meta")
    return type(meta) is dict and "mcp/www_authenticate" in meta


def _validate_relay_rpc_response(
    response: dict[str, object],
    expected_id: object,
) -> dict[str, object]:
    if response.get("jsonrpc") != "2.0" or response.get("id") != expected_id:
        raise RelayProtocolError("invalid-rpc-response")
    has_result = "result" in response
    has_error = "error" in response
    if has_result == has_error:
        raise RelayProtocolError("invalid-rpc-response")
    if has_result:
        if _is_mcp_auth_challenge_result(response):
            raise AuthRequiredError()
        return {"jsonrpc": "2.0", "id": expected_id, "result": response["result"]}
    err = response["error"]
    if type(err) is not dict or type(err.get("code")) is not int:
        raise RelayProtocolError("invalid-rpc-response")
    return _rpc_error(expected_id, err["code"], "Relay request refused.")


def _write_json_line(stream, payload: dict[str, object]) -> None:
    line = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8") + b"\n"
    stream.write(line)
    stream.flush()


def _read_bounded_line(stream, max_bytes: int) -> tuple[bytes | None, bool]:
    """Read one line from binary stream, returning `(line, oversized)`."""
    # Allow up to 2 extra bytes for CRLF line ending before deciding overflow.
    chunk = stream.readline(max_bytes + 2)
    if chunk == b"":
        return None, False
    if not chunk.endswith(b"\n"):
        if len(chunk) >= max_bytes + 2:
            # Drain remainder of oversized line without buffering it.
            while True:
                discard = stream.readline(4096)
                if not discard or discard.endswith(b"\n"):
                    break
            return b"", True
        # Final line at EOF without trailing newline.
        if len(chunk) > max_bytes:
            return b"", True
        return chunk, False
    stripped = chunk[:-2] if chunk.endswith(b"\r\n") else chunk[:-1]
    if len(stripped) > max_bytes:
        return b"", True
    return stripped, False


def run_stdio_bridge(
    transport: RelayTransport,
    stdin=None,
    stdout=None,
) -> int:
    """Run the closed read-only newline-delimited MCP stdio bridge loop."""
    in_stream = sys.stdin.buffer if stdin is None else stdin
    out_stream = sys.stdout.buffer if stdout is None else stdout

    while True:
        line, oversized = _read_bounded_line(in_stream, MCP_MAX_BODY_BYTES)
        if line is None:
            return 0
        if oversized:
            _write_json_line(
                out_stream,
                _rpc_error(None, JSONRPC_INVALID_REQUEST, "Request too large"),
            )
            continue
        if line == b"":
            continue
        try:
            message = parse_strict_json(line)
        except ValueError:
            _write_json_line(
                out_stream,
                _rpc_error(None, JSONRPC_PARSE_ERROR, "Parse error"),
            )
            continue

        forward, local_error = validate_mcp_request(message)
        if local_error is not None:
            _write_json_line(out_stream, local_error)
            continue
        assert forward is not None
        is_notification = forward["method"] == "notifications/initialized"
        ident = forward.get("id")
        try:
            reply = transport.post_json(forward, expect_body=not is_notification)
            if is_notification:
                continue
            if reply is None:
                raise RelayProtocolError("empty-response")
            validated = _validate_relay_rpc_response(reply, ident)
            _write_json_line(out_stream, validated)
        except AuthRequiredError:
            if not is_notification:
                _write_json_line(
                    out_stream,
                    _rpc_error(ident, JSONRPC_AUTH_REQUIRED, AUTH_REQUIRED_MESSAGE),
                )
        except RedirectRefusedError:
            if not is_notification:
                _write_json_line(
                    out_stream,
                    _rpc_error(
                        ident,
                        JSONRPC_REDIRECT_REFUSED,
                        "Relay request refused: redirects are not permitted.",
                    ),
                )
        except ResponseTooLargeError:
            if not is_notification:
                _write_json_line(
                    out_stream,
                    _rpc_error(
                        ident,
                        JSONRPC_RESPONSE_TOO_LARGE,
                        "Relay response refused: response exceeds size limit.",
                    ),
                )
        except RelayUnreachableError:
            if not is_notification:
                _write_json_line(
                    out_stream,
                    _rpc_error(ident, JSONRPC_UNREACHABLE, "Relay unreachable."),
                )
        except RelayTransportError:
            if not is_notification:
                _write_json_line(
                    out_stream,
                    _rpc_error(ident, JSONRPC_RELAY_ERROR, "Relay request failed."),
                )


def run_check(transport: RelayTransport) -> tuple[int, str]:
    """Send initialize + tools/list over HTTPS and return `(exit_code, verdict)`."""
    init_req: dict[str, object] = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "siteworthy-relay-bridge", "version": "1"},
        },
    }
    list_req: dict[str, object] = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/list",
    }
    try:
        init_raw = transport.post_json(init_req, expect_body=True)
        if init_raw is None:
            return 1, "refused: empty-response"
        init_reply = _validate_relay_rpc_response(init_raw, 1)
        init_result = init_reply.get("result")
        if (
            type(init_result) is not dict
            or type(init_result.get("protocolVersion")) is not str
            or type(init_result.get("serverInfo")) is not dict
        ):
            return 1, "refused: invalid-initialize"

        list_raw = transport.post_json(list_req, expect_body=True)
        if list_raw is None:
            return 1, "refused: empty-response"
        list_reply = _validate_relay_rpc_response(list_raw, 2)
        list_result = list_reply.get("result")
        if type(list_result) is not dict or type(list_result.get("tools")) is not list:
            return 1, "refused: invalid-tools-list"
        tools = list_result["tools"]
        seen: set[str] = set()
        for item in tools:
            if type(item) is not dict or type(item.get("name")) is not str:
                return 1, "refused: invalid-tools-list"
            tool_name = item["name"]
            if tool_name not in READ_ONLY_TOOL_SET or tool_name in seen:
                return 1, "refused: unexpected-tools"
            seen.add(tool_name)
        if not seen:
            return 1, "refused: empty-tools-list"
        return 0, "ok"
    except AuthRequiredError:
        return 1, "auth-required: " + AUTH_REQUIRED_MESSAGE
    except RelayUnreachableError:
        return 1, "unreachable"
    except RelayTransportError as exc:
        return 1, "refused: " + exc.reason


def _looks_like_secret_arg(arg: str) -> bool:
    lowered = arg.lower()
    for prefix in SECRET_FLAG_PREFIXES:
        if lowered == prefix or lowered.startswith(prefix + "="):
            return True
    if lowered.startswith("bearer "):
        return True
    if JWT_SHAPE_RE.fullmatch(arg):
        return True
    return False


def parse_cli_args(argv: list[str]) -> dict[str, object]:
    """Strictly parse CLI arguments, refusing tokens in argv without echoing."""
    for arg in argv:
        if _looks_like_secret_arg(arg):
            raise BridgeError(
                "secret-arg-refused",
                "tokens are not accepted in CLI arguments; use token_file or SITEWORTHY_RELAY_TOKEN",
            )

    list_sites = False
    check = False
    use_name: str | None = None
    profile_path: str | None = None

    idx = 0
    while idx < len(argv):
        arg = argv[idx]
        if arg == "--list-sites":
            if list_sites:
                raise BridgeError("invalid-args", "duplicate --list-sites flag")
            list_sites = True
            idx += 1
        elif arg == "--check":
            if check:
                raise BridgeError("invalid-args", "duplicate --check flag")
            check = True
            idx += 1
        elif arg == "--use":
            if use_name is not None or idx + 1 >= len(argv):
                raise BridgeError("invalid-args", "invalid --use argument")
            use_name = argv[idx + 1]
            idx += 2
        elif arg.startswith("--use="):
            if use_name is not None:
                raise BridgeError("invalid-args", "duplicate --use argument")
            use_name = arg[len("--use="):]
            idx += 1
        elif arg == "--profile":
            if profile_path is not None or idx + 1 >= len(argv):
                raise BridgeError("invalid-args", "invalid --profile argument")
            profile_path = argv[idx + 1]
            idx += 2
        elif arg.startswith("--profile="):
            if profile_path is not None:
                raise BridgeError("invalid-args", "duplicate --profile argument")
            profile_path = arg[len("--profile="):]
            idx += 1
        else:
            raise BridgeError("invalid-args", "unsupported CLI arguments")

    if list_sites and (check or use_name is not None or profile_path is not None):
        raise BridgeError("invalid-args", "--list-sites cannot be combined with other flags")
    if use_name is not None and profile_path is not None:
        raise BridgeError("invalid-args", "--use and --profile are mutually exclusive")
    if use_name is not None:
        validate_site_name(use_name)
    if profile_path is not None and not profile_path:
        raise BridgeError("invalid-args", "empty --profile path")

    return {
        "list_sites": list_sites,
        "check": check,
        "use": use_name,
        "profile": profile_path,
    }


def _emit_line(stream, text: str) -> None:
    if isinstance(stream, (io.RawIOBase, io.BufferedIOBase)):
        stream.write((text + "\n").encode("utf-8"))
        stream.flush()
    else:
        stream.write(text + "\n")
        stream.flush()


def main(
    argv: list[str] | None = None,
    *,
    env: dict[str, str] | None = None,
    opener=None,
    stdin=None,
    stdout=None,
    stderr=None,
    relay_dir: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> int:
    raw_argv = sys.argv[1:] if argv is None else list(argv)
    out_text = sys.stdout if stdout is None else stdout
    err_text = sys.stderr if stderr is None else stderr

    try:
        opts = parse_cli_args(raw_argv)
    except BridgeError as exc:
        _emit_line(err_text, "siteworthy-relay: refused: " + exc.diagnostic)
        return 2

    if opts["list_sites"]:
        try:
            target_dir = default_relay_dir(env) if relay_dir is None else relay_dir
            entries = list_site_profiles(target_dir)
        except ProfileError as exc:
            _emit_line(err_text, "siteworthy-relay: refused: " + exc.diagnostic)
            return 2
        for name, profile, err_reason in entries:
            if profile is not None and name is not None:
                if profile.site_label:
                    _emit_line(out_text, f"{name} ({profile.site_label})")
                else:
                    _emit_line(out_text, name)
            elif name is not None:
                _emit_line(out_text, f"{name} [invalid: {err_reason}]")
            else:
                _emit_line(out_text, f"(invalid) [invalid: {err_reason}]")
        return 0

    checking = bool(opts["check"])
    try:
        if opts["profile"] is not None:
            profile = load_profile_file(str(opts["profile"]))
        else:
            target_dir = default_relay_dir(env) if relay_dir is None else relay_dir
            if opts["use"] is not None:
                site_name = str(opts["use"])
            else:
                site_name = load_current_site_name(relay_dir=target_dir)
            profile = load_named_profile(site_name, relay_dir=target_dir)
        token = resolve_bearer_token(profile, env=env)
        transport = RelayTransport(
            profile.relay_url,
            token,
            timeout=timeout,
            opener=opener,
        )
    except BridgeError as exc:
        if checking:
            _emit_line(out_text, "refused: " + exc.reason)
            return 1
        _emit_line(err_text, "siteworthy-relay: refused: " + exc.diagnostic)
        return 2

    if checking:
        code, verdict = run_check(transport)
        _emit_line(out_text, verdict)
        return code

    in_bin = sys.stdin.buffer if stdin is None else stdin
    out_bin = sys.stdout.buffer if stdout is None else stdout
    return run_stdio_bridge(transport, stdin=in_bin, stdout=out_bin)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (BrokenPipeError, KeyboardInterrupt):
        raise SystemExit(2)

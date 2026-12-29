"""Club membership for the plugin: device sign-in, the stored token and its
offline check (docs/membership-token.md).

  siteworthy-mcp --sign-in          ask the account service for a code; show it and its link
  siteworthy-mcp --sign-in-finish   wait for the browser confirmation and keep the token
  siteworthy-mcp --membership       what the stored token says, checked offline; refreshed when due

The token is kept in ~/.config/siteworthy/membership under the launcher's file
rules (a directory you own with mode 700, a regular file with mode 600, never
through a link). It is sent only to the account service, never to the scan
service, a reader or any server. Nothing else in the plugin reads it: the
status line, the console and every read, approval, receipt, backup, restore,
rollback, export and leaving path work the same with no token, an expired one
or an ended membership.
"""

import base64
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time

# Pins. The account service's address and the public key of the token key.
# The private half stays in 1Password and the account service
# (docs/membership-token.md). With no key here, no token is accepted.
ACCOUNT_URL = "https://account.siteworthy.dev"
MEMBERSHIP_KEY_ID = "swm-1"
MEMBERSHIP_PUBLIC_KEY = "af5234625d24341365d1c4da67148d566d05a51fc4c7c06cbfd7fb8ae9d8c50f"
OFFLINE_DAYS = 14
# Refresh a token once it is a week old, when online.
REFRESH_AFTER_DAYS = 7
DAY = 86400

TOKEN_FILE = "membership"
PENDING_FILE = "sign-in"
DOMAIN = b"siteworthy/membership-token/v1\x00"
B64URL = re.compile(r"[A-Za-z0-9_-]+")
SERVER = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
USER_CODE = re.compile(r"[BCDFGHJKLMNPQRSTVWXZ]{4}-[BCDFGHJKLMNPQRSTVWXZ]{4}")
DEVICE_CODE = re.compile(r"[A-Za-z0-9_-]{20,100}")
CLAIMS = {"kid", "member", "plan", "state", "server", "iat", "exp"}

_SPEC = importlib.util.spec_from_file_location(
    "siteworthy_launcher", os.path.join(os.path.dirname(os.path.abspath(__file__)), "summary.py"))
launcher = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(launcher)


# --- Ed25519 verification (RFC 8032, section 5.1.7) ----------------------------
# Verification only, over public data, so it need not run in constant time.
# The standard library has no Ed25519, and macOS's LibreSSL cannot verify it.

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _x(y, sign):
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _I % _P
    if (x * x - x2) % _P:
        return None
    return _P - x if (x & 1) != sign else x


_GY = 4 * pow(5, _P - 2, _P) % _P
_GX = _x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _add(a, b):
    p = (a[1] - a[0]) * (b[1] - b[0]) % _P
    q = (a[1] + a[0]) * (b[1] + b[0]) % _P
    r = 2 * a[3] * b[3] * _D % _P
    s = 2 * a[2] * b[2] % _P
    e, f, g, h = q - p, s - r, s + r, q + p
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _mul(n, point):
    result = (0, 1, 1, 0)
    while n:
        if n & 1:
            result = _add(result, point)
        point = _add(point, point)
        n >>= 1
    return result


def _point(raw):
    y = int.from_bytes(raw, "little")
    sign, y = y >> 255, y & (2 ** 255 - 1)
    x = _x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def ed25519_verify(public, message, signature):
    if len(public) != 32 or len(signature) != 64:
        return False
    a, r = _point(public), _point(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if a is None or r is None or s >= _L:
        return False
    k = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % _L
    left, right = _mul(s, _G), _add(r, _mul(k, a))
    return ((left[0] * right[2] - right[0] * left[2]) % _P == 0
            and (left[1] * right[2] - right[1] * left[2]) % _P == 0)


# --- The token -----------------------------------------------------------------

def _b64(text):
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if base64.urlsafe_b64encode(raw).decode().rstrip("=") != text:
        raise ValueError("not canonical base64url")
    return raw


def key_format(public):
    return type(public) is str and re.fullmatch(r"[0-9a-f]{64}", public) is not None


def read_token(token, keys=None):
    """The claims of a token signed by a pinned key, or None. Time is not checked here."""
    keys = {MEMBERSHIP_KEY_ID: MEMBERSHIP_PUBLIC_KEY} if keys is None else keys
    if type(token) is not str or len(token) > 1024:
        return None
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "swm1" or not all(B64URL.fullmatch(p) for p in parts[1:]):
        return None
    try:
        signature = _b64(parts[2])
        claims = json.loads(_b64(parts[1]).decode("utf-8"), object_pairs_hook=launcher.unique,
                            parse_float=launcher.finite, parse_constant=launcher.refuse)
    except (ValueError, UnicodeError, RecursionError):
        return None
    if type(claims) is not dict or set(claims) != CLAIMS:
        return None
    public = keys.get(claims["kid"]) if type(claims["kid"]) is str else None
    if not key_format(public):
        return None
    if not ed25519_verify(bytes.fromhex(public), DOMAIN + parts[1].encode("ascii"), signature):
        return None
    whole = lambda v: type(v) is int and 0 < v < 2 ** 53
    if (not whole(claims["member"]) or claims["plan"] not in ("club", "agency")
            or claims["state"] not in ("active", "grace", "ended")
            or not (claims["server"] is None or (type(claims["server"]) is str and SERVER.fullmatch(claims["server"])))
            or not whole(claims["iat"]) or not whole(claims["exp"]) or claims["exp"] <= claims["iat"]):
        return None
    return claims


def life(claims, now):
    """current (before exp), offline (up to 14 days after) or expired."""
    if now <= claims["exp"]:
        return "current"
    return "offline" if now <= claims["exp"] + OFFLINE_DAYS * DAY else "expired"


def current_issue(claims, now):
    # Offline grace belongs to a stored token. The account service can date
    # a replacement one second ahead when a server moves in the same second.
    return claims["iat"] <= now + 1 and life(claims, now) == "current"


def day(seconds):
    return time.strftime("%Y-%m-%d", time.gmtime(seconds))


def describe(claims, now):
    """One fixed line for a checked token. Only validated words, names and dates are printed."""
    state = life(claims, now)
    if state == "expired":
        return "Siteworthy membership: signed out (the stored sign-in ended " + day(claims["exp"] + OFFLINE_DAYS * DAY) + "). Sign in again."
    agency = claims["plan"] == "agency"
    if claims["state"] == "ended":
        words = ("Agency plan" if agency else "Club membership") + " ended · security fixes still download"
    else:
        words = ("Agency, " if agency else "Club, ") + claims["state"]
    # An agency has several servers; its account page lists them.
    if not agency:
        # An existing server may stay unregistered: nothing waits for it (issue #1392).
        words += " · " + ("server " + claims["server"] if claims["server"] else "no server on the account")
    until = day(claims["exp"] + OFFLINE_DAYS * DAY)
    if state == "offline":
        return "Siteworthy membership: " + words + " · offline, works until " + until + ". Connect to refresh."
    return "Siteworthy membership: " + words + " · works offline until " + until


# --- Files, under the launcher's rules ---------------------------------------------

def config_directory():
    home = os.environ.get("HOME", "")
    if not os.path.isabs(home):
        raise launcher.Refused(launcher.UNSAFE + ": HOME is not an absolute path")
    path = os.path.join(home, ".config/siteworthy")
    if not os.path.lexists(path):
        os.makedirs(os.path.join(home, ".config"), exist_ok=True)
        os.mkdir(path, 0o700)
    return launcher.config_directory()


def read_private(name):
    directory = config_directory()
    try:
        return launcher.private_file(name, directory, 4096, name).decode("ascii")
    except FileNotFoundError:
        return None
    finally:
        os.close(directory)


def write_private(name, text):
    directory = config_directory()
    temporary = name + ".tmp"
    try:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, text.encode("ascii"))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        os.close(directory)


def remove_private(name):
    directory = config_directory()
    try:
        os.unlink(name, dir_fd=directory)
    except FileNotFoundError:
        pass
    finally:
        os.close(directory)


def note_plan(claims, now):
    """Leave the plan for the Member start line in `first-run` (issue #986), so
    the start line never reads the token. A current or offline Club token keeps
    `plan=club` and the registered `server`; a verified end leaves only the closed plan marker.
    An Agency token does the same with `plan=agency`. An earlier `plan=agency` stays
    unless a current or offline token says otherwise.
    Every other value, such as an earlier free scan, stays. The start line is a
    help, not a gate: a file that cannot be written leaves the token kept."""
    try:
        directory = config_directory()
        try:
            # Serialize the read and replacement with local scan removal.
            # A delayed membership update must not put a forgotten site back.
            fcntl.flock(directory, fcntl.LOCK_EX)
            update_plan(directory, claims, now)
        finally:
            os.close(directory)
    except (launcher.Refused, OSError):
        pass


def update_plan(directory, claims, now):
    marker = launcher.locked_first_run(directory)
    live = claims is not None and life(claims, now) != "expired"
    if marker.get("plan") == "agency" and not live:
        return
    kept = {k: v for k, v in marker.items() if k not in ("plan", "server")}
    if live and claims["state"] == "ended":
        kept["plan"] = claims["plan"] + "-ended"
    elif live:
        kept["plan"] = claims["plan"]
        if claims["plan"] == "club" and claims["server"]:
            kept["server"] = claims["server"]
    if kept == marker:
        return
    text = "".join(k + "=" + kept[k] + "\n" for k in sorted(kept))
    launcher.replace_private(directory, launcher.FIRST_RUN, text.encode("ascii"))


# --- The account service -------------------------------------------------------------

def _quoted(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def request(path, body=None, token=None):
    """POST to the account service; (HTTP status, JSON object or None). Status 0 when it
    cannot be reached. Secrets go to curl on stdin, never on its command line."""
    config = ["url = " + _quoted(ACCOUNT_URL + path), "request = POST",
              'header = "content-type: application/json"',
              "data-binary = " + _quoted(json.dumps(body or {}, separators=(",", ":")))]
    if token is not None:
        config.append("header = " + _quoted("authorization: Bearer " + token))
    try:
        result = subprocess.run(["curl", "-sS", "--proto", "=https", "--tlsv1.2", "-m", "20", "-K", "-",
                                 "-w", "\n%{http_code}"], input="\n".join(config) + "\n",
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return 0, None
    body_text, _, code = result.stdout.rpartition("\n")
    if result.returncode != 0 or not code.isdigit() or len(body_text) > 65536:
        return 0, None
    try:
        data = json.loads(body_text, object_pairs_hook=launcher.unique, parse_float=launcher.finite,
                          parse_constant=launcher.refuse)
    except (ValueError, RecursionError):
        data = None
    return int(code), data if type(data) is dict else None


# --- Commands -----------------------------------------------------------------------

def unavailable(label="sign-in"):
    print(f"Siteworthy {label}: this plugin cannot verify Club membership. "
          "Club sign-in is unavailable in this build. If scan_site is available, you can still request a public scan. Existing reader access is separate.")
    return 1


def sign_in():
    if not key_format(MEMBERSHIP_PUBLIC_KEY):
        return unavailable()
    status, data = request("/device/code")
    if status != 200 or not data:
        print("Siteworthy sign-in: the account service could not be reached. Try again when online.")
        return 1
    code, device = data.get("user_code"), data.get("device_code")
    expires, interval = data.get("expires_in"), data.get("interval")
    if (type(code) is not str or not USER_CODE.fullmatch(code) or type(device) is not str
            or not DEVICE_CODE.fullmatch(device) or type(expires) is not int or not 0 < expires <= 3600
            or type(interval) is not int or not 0 <= interval <= 60):
        print("Siteworthy sign-in: the account service answered in a way this plugin does not read.")
        return 1
    now = int(time.time())
    write_private(PENDING_FILE, json.dumps({"device_code": device, "user_code": code,
                                            "expires": now + expires, "interval": interval}) + "\n")
    print("Siteworthy sign-in: open " + ACCOUNT_URL + "/device?code=" + code)
    print("Check that the page shows " + code + ", then press Confirm. The code works for "
          + str(expires // 60) + " minutes.")
    return 0


def sign_in_finish(wait=100):
    if not key_format(MEMBERSHIP_PUBLIC_KEY):
        return unavailable()
    try:
        pending = json.loads(read_private(PENDING_FILE) or "null")
        device, expires, interval = pending["device_code"], pending["expires"], pending["interval"]
        if (not DEVICE_CODE.fullmatch(device) or type(expires) is not int
                or type(interval) is not int or not 0 <= interval <= 60):
            raise ValueError("pending")
    except (TypeError, KeyError, ValueError):
        print("Siteworthy sign-in: no sign-in is waiting. Start one with --sign-in.")
        return 1
    interval = interval or 5  # Use the service's default instead of polling without a delay.
    stop = min(time.time() + wait, expires)
    # Check again after every sleep, including a laptop waking up late.
    while time.time() < stop:
        status, data = request("/device/token", {"device_code": device})
        if status == 200 and data and type(data.get("token")) is str:
            claims = read_token(data["token"])
            remove_private(PENDING_FILE)
            if claims is None:
                print("Siteworthy sign-in: the account service sent a token this plugin cannot check. "
                      "Update the plugin, then sign in again.")
                return 1
            now = int(time.time())
            if not current_issue(claims, now):
                print("Siteworthy sign-in: the new token is outside its validity period. "
                      "Check this computer's clock, then start again with --sign-in.")
                return 1
            write_private(TOKEN_FILE, data["token"] + "\n")
            note_plan(claims, now)
            print(describe(claims, now))
            return 0
        if status in (0, 408, 429) or 500 <= status < 600:
            if time.time() >= expires:
                break
            # The service issues a token only once. A lost reply is ambiguous.
            # Preserve the pending code for an explicit retry.
            print("Siteworthy sign-in: the account service did not confirm the result. "
                  "The code may already have been used. Wait a moment, then run --sign-in-finish again.")
            return 1
        error = data.get("error") if data else None
        if status == 400 and error == "slow_down":
            interval += 5
        elif not (status == 400 and error == "authorization_pending"):
            remove_private(PENDING_FILE)
            if status == 400 and error == "expired_token":
                print("Siteworthy sign-in: the code expired or was already used. Start again with --sign-in.")
            elif status in (401, 403) or (status == 400 and error == "access_denied"):
                print("Siteworthy sign-in: access was denied. Check your Club account before starting again.")
            else:
                print("Siteworthy sign-in: the account service did not return a usable answer. "
                      "Check your Club account before starting again.")
            return 1
        if time.time() + interval >= stop:
            break
        time.sleep(interval)
    if time.time() + interval >= expires:
        remove_private(PENDING_FILE)
        print("Siteworthy sign-in: the code expired or will expire before the next check. Start again with --sign-in.")
    else:
        print("Siteworthy sign-in: not confirmed yet. Confirm in the browser, then run --sign-in-finish again.")
    return 1


def membership():
    token = read_private(TOKEN_FILE)
    token = token[:-1] if token and token.endswith("\n") else token
    now = int(time.time())
    if not key_format(MEMBERSHIP_PUBLIC_KEY):
        # As for any unverifiable token, retire only the stale Club hint.
        note_plan(None, now)
        return unavailable("membership")
    if not token:
        note_plan(None, now)
        print("Siteworthy membership: not signed in. Club members sign in with --sign-in.")
        return 1
    claims = read_token(token)
    if claims is None:
        note_plan(None, now)
        print("Siteworthy membership: the stored sign-in cannot be checked by this plugin. Sign in again.")
        return 1
    if now >= claims["iat"] + REFRESH_AFTER_DAYS * DAY and life(claims, now) != "expired":
        status, data = request("/device/refresh", token=token)
        fresh = read_token(data.get("token")) if status == 200 and data else None
        now = int(time.time())
        if (fresh is not None and current_issue(fresh, now)
                and fresh["member"] == claims["member"] and fresh["iat"] >= claims["iat"]):
            write_private(TOKEN_FILE, data["token"] + "\n")
            claims = fresh
    note_plan(claims, now)
    print(describe(claims, now))
    return 0 if life(claims, now) != "expired" else 1


def main(argv):
    commands = {"--sign-in": sign_in, "--sign-in-finish": sign_in_finish, "--membership": membership}
    if len(argv) != 1 or argv[0] not in commands:
        launcher.fail("unsupported launcher arguments")
    try:
        return commands[argv[0]]()
    except launcher.Refused as refusal:
        launcher.fail(str(refusal))
    except (OSError, UnicodeError):
        launcher.fail(launcher.UNSAFE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

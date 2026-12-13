"""Private last-scan facts. No page text, credentials or report URLs enter this file."""
from collections import Counter
import contextlib
import fcntl
import json
import os
import re
import secrets
import sys

from summary import FIRST_RUN, SCAN_KEYS, Refused, config_directory, locked_first_run, private_file

FILE = "scan-memory-v1.json"
MAX = 65536
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
GROUPS = ("security", "speed", "accessibility", "seo", "what-you-run")
FINDING = re.compile(r"(" + "|".join(GROUPS) + r")\.[a-z0-9][a-z0-9-]{0,62}")
MARKS = ("◐", "●", "○", "◌")


def valid_site(site):
    if not isinstance(site, str) or not 1 <= len(site) <= 253:
        return False
    labels = site.split(".")
    return len(labels) >= 2 and not labels[-1].isdigit() and all(LABEL.fullmatch(v) for v in labels)


def checked(entry):
    if not isinstance(entry, dict) or set(entry) != {"site", "time", "findings"}:
        raise ValueError()
    findings = entry["findings"]
    if not (valid_site(entry["site"]) and type(entry["time"]) is int and 0 < entry["time"] < 10**11
            and isinstance(findings, dict) and len(findings) <= 160
            and all(FINDING.fullmatch(k) and v in MARKS for k, v in findings.items())):
        raise ValueError()
    if any(n > 32 for n in Counter(k.split(".")[0] for k in findings).values()):
        raise ValueError()
    return entry


def read(directory):
    # A repeated finding ID could replace a failure with a passing mark.
    def unique(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError()
        return fields

    try:
        data = json.loads(private_file(FILE, directory, MAX, FILE), object_pairs_hook=unique)
    except FileNotFoundError:
        return []
    except RecursionError:
        raise ValueError() from None
    if not isinstance(data, list) or len(data) > 3:
        raise ValueError()
    if len({checked(item)["site"] for item in data}) != len(data):
        raise ValueError()
    return data


def latest_for_start():
    """Private startup facts only. Keep finding IDs and marks out of the public site list."""
    directory = config_directory()
    try:
        entries = read(directory)
    finally:
        os.close(directory)
    if not entries:
        return None
    entry = max(entries, key=lambda e: e["time"])
    findings = entry["findings"]
    groups = {key.split(".")[0] for key in findings}
    return entry["site"], entry["time"], Counter(findings.values()), groups == set(GROUPS)


def write(directory, entries):
    raw = json.dumps(entries, ensure_ascii=False, separators=(",", ":")).encode()
    if len(raw) > MAX:
        raise ValueError()
    replace(directory, FILE, raw)


def replace(directory, name, raw):
    tmp = ".scan-memory-" + secrets.token_hex(12)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp, dir_fd=directory)


def operate(action, value=None):
    try:
        directory = config_directory()
    except FileNotFoundError:
        if action != "remember":
            return {"sites": []}
        home = os.environ["HOME"]
        os.makedirs(os.path.join(home, ".config", "siteworthy"), mode=0o700, exist_ok=True)
        directory = config_directory()
    try:
        # Readers see either complete version. Writers serialize on the private directory
        # itself, which is stable across replacement of the data file.
        if action != "list":
            fcntl.flock(directory, fcntl.LOCK_EX)
        entries = read(directory)
        changes = None
        if action == "remember":
            item = checked(value)
            previous = next((e for e in entries if e["site"] == item["site"]), None)
            if previous and item["time"] < previous["time"]:
                return {"sites": public(entries), "older": True}
            # A cached or same-second result cannot establish a change.
            if previous and item["time"] == previous["time"]:
                return {"sites": public(entries), "changes": None}
            if previous:
                old, new = previous["findings"], item["findings"]
                attention = {k for k, v in old.items() if v in ("◐", "●")}
                current = {k for k, v in new.items() if v in ("◐", "●")}
                changes = {"fixed": sorted(k for k in attention if new.get(k) == "○"),
                           "new": sorted(current - attention), "unchanged": sorted(current & attention),
                           "not_checked": sorted(k for k in attention if new.get(k) in (None, "◌"))}
            entries = sorted([item] + [e for e in entries if e["site"] != item["site"]],
                             key=lambda e: e["time"], reverse=True)[:3]
            write(directory, entries)
        elif action == "forget" and valid_site(value):
            # Remove the fallback first. If the second write fails the current
            # facts remain available for a retry and the call reports failure.
            marker = locked_first_run(directory)
            if marker.get("scan_site") == value:
                kept_fields = "".join(k + "=" + v + "\n" for k, v in marker.items() if k not in SCAN_KEYS)
                replace(directory, FIRST_RUN, kept_fields.encode("ascii"))
            kept = [e for e in entries if e["site"] != value]
            if len(kept) != len(entries):
                write(directory, kept)
            entries = kept
        elif action != "list":
            raise ValueError()
        return {"sites": public(entries), "changes": changes}
    finally:
        os.close(directory)


def public(entries):
    return [{"site": e["site"], "time": e["time"],
             "needs_you": sum(v in ("◐", "●") for v in e["findings"].values())} for e in entries]


if __name__ == "__main__":
    try:
        action, = sys.argv[1:]
        raw = sys.stdin.buffer.read(MAX + 1)
        if len(raw) > MAX:
            raise ValueError()
        print(json.dumps(operate(action, json.loads(raw) if raw else None)))
    except (OSError, Refused, ValueError, TypeError, RecursionError):
        sys.exit(1)

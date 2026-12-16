"""Private week handoff. The watch credential stays between this computer and the scan service."""
import contextlib
import datetime as dt
import getpass
import http.client
import json
import os
import re
import secrets
import sys
import warnings
from urllib.parse import urlsplit

TOKEN = re.compile(r"[a-f0-9]{64}\.[A-Za-z0-9_-]{22}")
LINK = "week-link"
LIMIT = 65536
NO_WEEK = "Open the private report link in your email to see or start your daily check."
UNAVAILABLE = "The week could not be read. Open the private report link in your email."
UTC = dt.timezone.utc


def today():
    return dt.datetime.now(UTC).date()


def origin():
    parts = urlsplit(os.environ.get("SITEWORTHY_SCAN_URL", "https://scan.siteworthy.dev/scan"))
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password or
            parts.path != "/scan" or parts.query or parts.fragment):
        raise ValueError("scan service is not configured")
    return "https://" + parts.netloc


def token_from_url(link):
    parts = urlsplit(link)
    if (parts.scheme + "://" + parts.netloc != origin() or parts.query or parts.fragment or
            not parts.path.startswith("/week/") or not TOKEN.fullmatch(parts.path[6:])):
        raise ValueError("invalid watch link")
    return parts.path[6:]


def read_info(launcher):
    try:
        directory = launcher.config_directory()
        try:
            raw = launcher.private_file(LINK, directory, 2048, LINK)
        finally:
            os.close(directory)
        info = json.loads(raw)
        if (not isinstance(info, dict) or not launcher.SITE.fullmatch(info["site"]) or
                not TOKEN.fullmatch(info["token"]) or origin() != info["origin"]):
            return None
        dt.date.fromisoformat(info["ready_on"])
        return info
    except (OSError, ValueError, TypeError, KeyError, launcher.Refused):
        return None


def marker_directory(launcher):
    try:
        directory = launcher.config_directory()
    except FileNotFoundError:
        home = os.environ.get("HOME", "")
        if not os.path.isabs(home):
            raise ValueError("no local home")
        os.makedirs(os.path.join(home, ".config/siteworthy"), mode=0o700, exist_ok=True)
        directory = launcher.config_directory()
    return directory


def write_info(launcher, info, filename=LINK):
    directory = marker_directory(launcher)
    temp = filename + "-" + secrets.token_hex(12)
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            json.dump(info, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, filename, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp, dir_fd=directory)
        os.close(directory)


def fetch_week(token, visit=False):
    # A direct TLS connection. Never follows a redirect, consults a proxy or includes the link in an error.
    conn = http.client.HTTPSConnection(urlsplit(origin()).netloc, timeout=5)
    try:
        conn.request("POST" if visit else "GET", "/week/" + token, headers={"Accept": "application/json"})
        reply = conn.getresponse()
        if reply.status not in (200, 204):
            raise ValueError("watch unavailable")
        data = reply.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("week too large")
        return (reply.getheader("X-Siteworthy-Watch-Site"), reply.getheader("X-Siteworthy-Ready-On"),
                json.loads(data) if reply.status == 200 else None)
    finally:
        conn.close()


def read_remote(launcher, token, visit=False):
    site, ready, summary = fetch_week(token, visit)
    if not isinstance(site, str) or not launcher.SITE.fullmatch(site):
        raise ValueError("invalid watch site")
    date = dt.date.fromisoformat(ready)
    if date.isoformat() != ready:
        raise ValueError("invalid watch date")
    if summary is not None and (summary.get("version") != "scan-week-v1" or summary.get("site") != site):
        raise ValueError("invalid week")
    return site, date, summary


def public_week(launcher, visit=False):
    info = read_info(launcher)
    if not info:
        return None
    try:
        site, ready, summary = read_remote(launcher, info["token"], visit)
        if site != info["site"] or ready.isoformat() != info["ready_on"]:
            raise ValueError("watch changed")
        if today() < ready:
            return {"state": "collecting", "site": site, "ready_on": ready.isoformat(),
                    "days_in": max(0, 7 - (ready - today()).days)}
        if not summary or token_present(summary, info["token"]):
            return {"state": "unreadable"}
        if visit:
            # Cache only the observation that a week actually existed today, not the report or the link.
            with contextlib.suppress(OSError, ValueError, launcher.Refused):
                write_info(launcher, {"site": site, "ready_on": ready.isoformat(), "seen_on": today().isoformat()}, "week-ready")
        return summary
    except (OSError, ValueError, AttributeError, TypeError, http.client.HTTPException):
        return {"state": "unreadable"}


def token_present(summary, token):
    # Never echo a capability, including one mistakenly returned in a diagnostic or site value.
    return token in json.dumps(summary, ensure_ascii=True)


def start_line(launcher, marker):
    if "plan" in marker:
        return None
    info = read_info(launcher)
    if not info or marker.get("scan_site", info["site"]) != info["site"]:
        return None
    days = max(0, 7 - (dt.date.fromisoformat(info["ready_on"]) - today()).days)
    if days < 7:
        return "Siteworthy: %s has %d of 7 days in. Ask Figaro for your week." % (info["site"], days)
    try:
        directory = launcher.config_directory()
        try:
            seen = json.loads(launcher.private_file("week-ready", directory, 512, "week-ready"))
        finally:
            os.close(directory)
        if seen == {"site": info["site"], "ready_on": info["ready_on"], "seen_on": today().isoformat()}:
            return "Siteworthy: your week for %s is ready. Ask Figaro how it went." % info["site"]
    except (OSError, ValueError, launcher.Refused):
        pass
    # Hooks only read local data. The first answer reads the live result before claiming a verdict.
    return "Siteworthy: %s has reached day seven. Your week is due. Ask Figaro for the result." % info["site"]


def date_words(value):
    d = dt.date.fromisoformat(value)
    return "%s %d, %d" % (d.strftime("%B"), d.day, d.year)


def week_answer(week):
    if week is None:
        return NO_WEEK
    if week.get("state") == "collecting":
        return "%s has %d of 7 days in. Your first week is due on %s." % (
            week["site"], week["days_in"], date_words(week["ready_on"]))
    try:
        count = week["checks"]["ran"]
        if type(count) is not int or not 0 <= count <= 7 or week["checks"]["too_few"] is not (count < 4):
            raise ValueError
        line = "%s · Your week · %s to %s · %d of 7 checks ran" % (
            week["site"], date_words(week["period"]["from"]), date_words(week["period"]["to"]), count)
        if count < 4:
            line += " · Too few checks for a trend"
        first = week["recommendations"][0]["text"] if week["recommendations"] else "No recommendations this week."
        if type(first) is not str or not first.isprintable() or not 1 <= len(first.encode()) <= 240:
            raise ValueError
        return line + "\n" + first
    except (ValueError, KeyError, IndexError, TypeError):
        return UNAVAILABLE


def connect_week(launcher):
    # No argv, pipe, environment token, clipboard access, or fallback to echoed input.
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("Run this command in your own terminal to connect your week.")
        return 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = token_from_url(getpass.getpass("Paste the read-only week link from your daily-check page (hidden): "))
        site, ready, _ = read_remote(launcher, token)
        write_info(launcher, {"origin": origin(), "site": site, "token": token, "ready_on": ready.isoformat()})
        print("Your daily check for %s is connected on this computer." % site)
        return 0
    except (EOFError, OSError, ValueError, TypeError, AttributeError, http.client.HTTPException,
            getpass.GetPassWarning, launcher.Refused):
        print(UNAVAILABLE)
        return 1


def request_email(launcher, site, observed):
    if not launcher.SITE.fullmatch(site) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", observed):
        print("Run a fresh scan, then use its site and observation time.")
        return 1
    if not sys.stdin.isatty():
        print("Enter the email address in your own terminal.")
        return 1
    print("This saves the report and email for up to 12 months. You can delete them from the private report.")
    try:
        email = input("Where should Siteworthy send your private report link? ").strip()
        if not email or len(email.encode()) > 254:
            raise ValueError
        body = json.dumps({"site": site, "observed_at": observed, "email": email}).encode()
        conn = http.client.HTTPSConnection(urlsplit(origin()).netloc, timeout=25)
        try:
            conn.request("POST", "/reports", body, {"Content-Type": "application/json"})
            reply = conn.getresponse()
            if reply.status != 202:
                raise ValueError
        finally:
            conn.close()
        print("Check your email. Confirm the address if asked, then open the private report and choose Start or manage daily checks.")
        return 0
    except (EOFError, OSError, ValueError, http.client.HTTPException):
        print("The email step did not finish. Check your inbox before trying a fresh scan.")
        return 1

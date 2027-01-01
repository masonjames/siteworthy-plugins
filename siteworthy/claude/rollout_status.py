"""Read-only status of the signed rollout on this Mac (~/.siteworthy-rollout).

Answers "Where is the rollout?" in one call (issue #1699, docs/rollout.md).
Reads only the signed plan (plan.json), the journal (journal.jsonl), and for
an account paste wait the validated image digest in account-image. Never reads
raw logs, never modifies any file, never starts/retries/stops/signs a rollout,
and never treats any input text as an approval.
"""

import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True

TOOL_NAME = "rollout_status"
VERSION = "siteworthy-rollout-status-v1"
LAUNCHD_LABEL = "dev.siteworthy.rollout"
DEFAULT_HOME_DISPLAY = "~/.siteworthy-rollout"
# launchd runs dev.siteworthy.rollout every 300s (scripts/rollout/mac/install.sh).
# Three missed intervals (15 minutes) means the Mac slept or the program stopped checking.
STALE_LOOKED_SECONDS = 15 * 60
MAX_PLAN_BYTES = 64 * 1024
MAX_JOURNAL_BYTES = 2 * 1024 * 1024
MAX_IMAGE_FILE_BYTES = 256
MAX_SUMMARY_CHARS = 240

FOLDER_RE = re.compile(r"^[1-9][0-9]*(-[1-9][0-9]*)?$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
SITE_STEPS = ("account", "www", "docs")
NO_WAY_BACK = frozenset(("plugins", "night"))
# rollout.py writes nothing while these steps wait for their moment.
START_WAITS = {
    "night": "the lab's scheduled night runs on the new release",
    **dict.fromkeys(("sw-agency-a-1", "platform-core", "prod"),
                    "its checks before a start, which can be from 8 AM to 6 PM Eastern"),
}
IMAGE_RES = {
    step: re.compile(rf"^ghcr\.io/masonjames/siteworthy-{step}@sha256:[0-9a-f]{{64}}$")
    for step in SITE_STEPS
}
USER_HOME_PATH_RE = re.compile(r"(?:/Users|/home)/[^/\s\"'<>:;,()]+")
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]+PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]+PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bop://[^\s\"']+"),
    re.compile(r"(?i)\b(authorization\s*:\s*bearer\s+|x-api-key\s*:\s*|bearer\s+)[^\s\"',;]+"),
    re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\s*[:=]\s*[^\s\"',;]+"),
)

TOOL = {
    "name": TOOL_NAME,
    "title": "Rollout status",
    "description": (
        "Read-only status of the signed rollout on this Mac (~/.siteworthy-rollout). "
        "Answers 'Where is the rollout?' in one call: release, plan folder, expiry, stop issue, "
        "the current step, each step's state and last event time, what waits for a person (image, where, since when), "
        "the last failure and way back, answer age, and whether the rollout program is loaded and "
        "when it last looked. Takes no arguments, changes nothing, and accepts no approvals."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    "annotations": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "_meta": {"securitySchemes": [{"type": "noauth"}]},
}


def utc_iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(value):
    if type(value) is not str or not TIMESTAMP_RE.fullmatch(value):
        return None
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return None


def human_age(seconds):
    if seconds is None:
        return "unknown"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, rem_s = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {rem_s}s" if rem_s else f"{minutes}m"
    hours, rem_m = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h {rem_m}m" if rem_m else f"{hours}h"
    days, rem_h = divmod(hours, 24)
    return f"{days}d {rem_h}h" if rem_h else f"{days}d"


def default_home():
    home = os.environ.get("HOME", "")
    if not os.path.isabs(home):
        return None
    return Path(home) / ".siteworthy-rollout"


def available(home=None):
    """True when this Mac has a ~/.siteworthy-rollout directory."""
    root = default_home() if home is None else Path(home)
    if root is None:
        return False
    try:
        return root.is_dir()
    except OSError:
        return False


def default_program_loaded():
    """Ask launchd about dev.siteworthy.rollout without changing it.

    False: not loaded. None: launchd did not answer. "running": it works now.
    "failing": its last run ended with an error. True: loaded, between two runs.
    """
    if sys.platform != "darwin":
        return False
    try:
        run = subprocess.run(
            ["/bin/launchctl", "print", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if run.returncode != 0:
        return False
    # The first state is the job's own. Later ones belong to its parts.
    state = re.search(r"^\s*state = (.+)$", run.stdout, re.M)
    if state and state.group(1).strip() == "running":
        return "running"
    code = re.search(r"^\s*last exit code = (\d+)", run.stdout, re.M)
    return "failing" if code and code.group(1) != "0" else True


def sanitize_text(text, extra_paths=()):
    """Remove local user paths, secrets, and multiline noise from a journal detail."""
    if type(text) is not str:
        return ""
    cleaned = text
    for raw in extra_paths:
        if raw and type(raw) is str:
            cleaned = cleaned.replace(raw, "~")
    home_env = os.environ.get("HOME", "")
    if home_env and os.path.isabs(home_env):
        cleaned = cleaned.replace(home_env, "~")
    cleaned = USER_HOME_PATH_RE.sub("~", cleaned)
    for pattern in SECRET_PATTERNS:
        cleaned = pattern.sub("[redacted]", cleaned)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > MAX_SUMMARY_CHARS:
        cleaned = cleaned[: MAX_SUMMARY_CHARS - 3].rstrip() + "..."
    return cleaned


def _read_bounded(path, limit):
    with open(path, "rb") as fh:
        data = fh.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file exceeds size limit")
    return data


def _read_plan(folder):
    plan_path = folder / "plan.json"
    if not plan_path.is_file():
        return None, "missing signed plan"
    try:
        raw = _read_bounded(plan_path, MAX_PLAN_BYTES)
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None, "unreadable signed plan"
    if not isinstance(data, dict):
        return None, "unreadable signed plan"
    sequence = data.get("sequence")
    expires_at = data.get("expires_at")
    stop_issue = data.get("stop_issue")
    steps = data.get("steps")
    if (type(sequence) is not int or sequence < 1
            or type(stop_issue) is not int or stop_issue < 0
            or (expires_at is not None and parse_utc(expires_at) is None)
            or not isinstance(steps, list)):
        return None, "unreadable signed plan"
    parsed_steps = []
    for item in steps:
        if not isinstance(item, dict) or type(item.get("name")) is not str or not item["name"]:
            return None, "unreadable signed plan"
        settings = item.get("settings")
        if settings is None:
            settings = {}
        elif not isinstance(settings, dict):
            return None, "unreadable signed plan"
        parsed_steps.append({"name": item["name"], "settings": settings})
    return {
        "release": sequence,
        "expires_at": expires_at,
        "stop_issue": stop_issue,
        "steps": parsed_steps,
    }, None


def _read_journal(folder):
    """Read journal.jsonl strictly. Returns (events, readable, error_reason)."""
    journal_path = folder / "journal.jsonl"
    try:
        if not journal_path.exists():
            return [], False, "missing journal"
        raw = _read_bounded(journal_path, MAX_JOURNAL_BYTES)
        text = raw.decode("utf-8")
    except (OSError, ValueError, UnicodeDecodeError):
        return [], False, "unreadable journal"
    if not text:
        return [], True, None
    lines = text.split("\n")
    # rollout.py drops a trailing half-line written during a power cut (lines[:-1]).
    # If there is no newline at all, treat the single line as corrupt unless valid JSON.
    if len(lines) == 1:
        try:
            rec = json.loads(lines[0])
        except ValueError:
            return [], False, "unreadable journal"
        if not isinstance(rec, dict) or type(rec.get("event")) is not str:
            return [], False, "unreadable journal"
        return [rec], True, None
    events = []
    for line in lines[:-1]:
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            return events, False, "unreadable journal"
        if not isinstance(rec, dict) or type(rec.get("event")) is not str:
            return events, False, "unreadable journal"
        events.append(rec)
    return events, True, None


def _refusal(folder, started, extra_paths):
    """The launcher's refusal as the event that ended this rollout, or None."""
    path = folder / "refused"
    try:
        at = utc_iso(path.stat().st_mtime)
    except FileNotFoundError:
        return None
    except OSError:
        at = None
    try:
        reason = sanitize_text(_read_bounded(path, MAX_PLAN_BYTES).decode("utf-8"), extra_paths)
    except (OSError, ValueError):
        reason = ""
    look = "LOOK NOW: it had started, and a change can be unfinished. " if started else ""
    return {"at": at, "event": "stopped", "step": "",
            "detail": f"{look}The signed plan was refused, so nothing more starts. {reason}".strip()}


def _current_step(steps, events, extra_paths):
    """The step that the rollout is at, and why it waits. Call it only before the end."""
    now = next((s for s in steps if s["state"] != "passed"), None)
    if now is None:
        return None
    if now["state"] == "not started":
        now["state"] = "waiting"  # the program is at this step, but has not begun to change anything
    reason = None
    if now["state"] == "waiting":
        last = next((e for e in reversed(events) if e.get("step") == now["name"]), {})
        if last.get("event") in ("asked", "back-asked", "reminded"):
            reason = "a person"
        elif last.get("event") == "not-started":
            reason = sanitize_text(last.get("detail", ""), extra_paths) or "other work on the server"
        else:
            reason = START_WAITS.get(now["name"], "its checks before a start")
    github = next((e for e in reversed(events) if e.get("event") in ("no-github", "github")), {})
    if github.get("event") == "no-github":
        since = github.get("at") if parse_utc(github.get("at")) is not None else "an unknown time"
        reason = f"GitHub, which this Mac can't read since {since}, so no step starts" + (f"; then {reason}" if reason else "")
    return {"name": now["name"], "state": now["state"], "waits_for": reason}


def _folder_key(path):
    return [int(part) for part in path.name.split("-")]


def _select_folder(home):
    """Select the active unfinished rollout (oldest first), or the most recent rollout folder."""
    try:
        entries = list(home.iterdir())
    except OSError:
        return None, "unreadable rollout home"
    candidates = [
        p for p in entries
        if FOLDER_RE.fullmatch(p.name) and p.is_dir()
        and ((p / "plan.sig.json").is_file() or (p / "plan.json").is_file() or (p / "journal.jsonl").is_file())
    ]
    if not candidates:
        return None, "no rollout found"
    candidates.sort(key=_folder_key)
    unfinished = []
    for folder in candidates:
        if (folder / "refused").exists():
            continue
        events, readable, _ = _read_journal(folder)
        if not readable:
            if (folder / "plan.sig.json").is_file() or (folder / "plan.json").is_file():
                unfinished.append(folder)
            continue
        names = {e.get("event") for e in events}
        if not (names & {"finished", "stopped"}):
            unfinished.append(folder)
    if unfinished:
        return unfinished[0], None
    return candidates[-1], None


def _validated_image(step_name, value):
    pattern = IMAGE_RES.get(step_name)
    if pattern is None or type(value) is not str:
        return None
    cleaned = value.strip()
    return cleaned if pattern.fullmatch(cleaned) else None


def _paste_image(folder, step_name, settings, kind):
    if kind == "back-asked":
        return _validated_image(step_name, settings.get("previous_image"))
    if step_name in ("www", "docs"):
        return _validated_image(step_name, settings.get("image"))
    if step_name == "account":
        built = folder / "account-image"
        try:
            if built.is_file():
                raw = _read_bounded(built, MAX_IMAGE_FILE_BYTES).decode("utf-8").strip()
                return _validated_image("account", raw)
        except (OSError, ValueError, UnicodeDecodeError):
            return None
    return None


def _last_looked_epoch(home, folder, last_event_epoch):
    """Best read-only estimate of when the rollout program last looked, without reading logs."""
    stamps = []
    if last_event_epoch is not None:
        stamps.append(last_event_epoch)
    candidates = [home / f"{LAUNCHD_LABEL}.log"]
    if folder is not None:
        candidates.append(folder / "journal.jsonl")
    for path in candidates:
        try:
            st = os.stat(path)
            if st.st_mtime > 0:
                stamps.append(st.st_mtime)
        except OSError:
            continue
    return max(stamps) if stamps else None


def _running_version_after(step_name, settings, way_back):
    if way_back == "passed":
        if step_name in ("lab", "sw-agency-a-1", "platform-core"):
            prev = settings.get("from")
            if type(prev) is str and prev.isdigit():
                return f"release {prev}"
            return "previous standalone programs"
        if step_name in SITE_STEPS:
            prev_img = _validated_image(step_name, settings.get("previous_image"))
            return prev_img or "previous image"
        if step_name == "prod":
            return "previous standalone program"
        return "previous version"
    if way_back == "not_possible":
        return "unknown (step cannot be rolled back)"
    if way_back == "failed":
        return "unknown (previous version not confirmed)"
    if way_back in ("working", "waiting_for_person"):
        return "unknown (way back in progress)"
    return "unknown"


def _compute_steps_and_state(folder, plan, events, extra_paths):
    step_defs = plan["steps"] if plan else []
    settings_by_step = {s["name"]: s["settings"] for s in step_defs}

    # Include any step mentioned in journal even if plan was missing.
    ordered_names = [s["name"] for s in step_defs]
    for ev in events:
        step = ev.get("step")
        if type(step) is str and step and step not in ordered_names:
            ordered_names.append(step)

    finished_event = next((e for e in reversed(events) if e.get("event") == "finished"), None)
    stopped_event = next((e for e in reversed(events) if e.get("event") == "stopped"), None)
    terminal = finished_event is not None or stopped_event is not None

    steps_out = []
    waiting_for_person = None
    last_failure = None

    for name in ordered_names:
        step_events = [e for e in events if e.get("step") == name]
        if not step_events:
            steps_out.append({"name": name, "state": "not started", "last_event_at": None})
            continue
        last_ev = step_events[-1]
        last_name = last_ev.get("event", "")
        last_at = last_ev.get("at") if parse_utc(last_ev.get("at")) is not None else None

        if last_name == "passed":
            state = "passed"
        elif last_name in ("failed", "restored"):
            state = "failed"
        elif last_name in ("started", "applied", "back-started"):
            state = "failed" if stopped_event is not None else "working"
        elif last_name in ("asked", "back-asked", "reminded"):
            ask_ev = next((e for e in reversed(step_events) if e.get("event") in ("asked", "back-asked")), None)
            ask_kind = ask_ev.get("event") if ask_ev else "asked"
            if stopped_event is not None:
                state = "failed" if ask_kind == "back-asked" else "not started"
            else:
                state = "waiting"
                if waiting_for_person is None:
                    reminded_ev = last_ev if last_name == "reminded" else None
                    waiting_for_person = {
                        "step": name,
                        "action": "paste_previous_image" if ask_kind == "back-asked" else "paste_image",
                        "image": _paste_image(folder, name, settings_by_step.get(name, {}), ask_kind),
                        "where": f"Dokploy -> siteworthy-{name}" if name in SITE_STEPS else name,
                        "since": ask_ev.get("at") if ask_ev and parse_utc(ask_ev.get("at")) is not None else last_at,
                        "reminded_at": reminded_ev.get("at") if reminded_ev and parse_utc(reminded_ev.get("at")) is not None else None,
                    }
        elif last_name == "not-started":
            state = "not started" if stopped_event is not None else "waiting"
        else:
            state = "working" if not terminal else "failed"

        steps_out.append({"name": name, "state": state, "last_event_at": last_at})

    # Determine last_failure (most recent failed step or rollout-level stop).
    failed_events = [e for e in events if e.get("event") == "failed" and type(e.get("step")) is str and e.get("step")]
    if failed_events:
        fev = failed_events[-1]
        fname = fev["step"]
        f_idx = events.index(fev)
        after = [e for e in events[f_idx + 1:] if e.get("step") == fname]
        after_names = [e.get("event") for e in after]
        if "restored" in after_names:
            wb_ev = next(e for e in reversed(after) if e.get("event") == "restored")
            way_back, way_back_at = "passed", wb_ev.get("at")
        elif fname in NO_WAY_BACK:
            way_back, way_back_at = "not_possible", stopped_event.get("at") if stopped_event else fev.get("at")
        elif after and after[-1].get("event") in ("back-asked", "reminded") and stopped_event is None:
            way_back, way_back_at = "waiting_for_person", after[-1].get("at")
        elif after and after[-1].get("event") == "back-started" and stopped_event is None:
            way_back, way_back_at = "working", after[-1].get("at")
        elif stopped_event is not None:
            way_back, way_back_at = "failed", stopped_event.get("at")
        else:
            way_back, way_back_at = "working", fev.get("at")

        reason = sanitize_text(fev.get("detail", ""), extra_paths) or f"{fname} failed"
        last_failure = {
            "step": fname,
            "at": fev.get("at") if parse_utc(fev.get("at")) is not None else None,
            "summary": reason,
            "way_back": way_back,
            "way_back_at": way_back_at if parse_utc(way_back_at) is not None else None,
            "running_version": _running_version_after(fname, settings_by_step.get(fname, {}), way_back),
        }
    elif stopped_event is not None:
        reason = sanitize_text(stopped_event.get("detail", ""), extra_paths) or "rollout stopped"
        last_failure = {
            "step": None,
            "at": stopped_event.get("at") if parse_utc(stopped_event.get("at")) is not None else None,
            "summary": reason,
            "way_back": "unknown" if "LOOK NOW" in reason else "not_needed",
            "way_back_at": stopped_event.get("at") if parse_utc(stopped_event.get("at")) is not None else None,
            "running_version": "unknown" if "LOOK NOW" in reason else "unchanged",
        }

    if finished_event is not None:
        journal_status = "passed"
    elif stopped_event is not None:
        journal_status = "failed"
    elif waiting_for_person is not None or any(s["state"] == "waiting" for s in steps_out):
        journal_status = "waiting"
    elif any(s["state"] == "working" for s in steps_out):
        journal_status = "working"
    elif any(s["state"] == "failed" for s in steps_out):
        journal_status = "failed"
    elif steps_out:
        journal_status = "waiting"
    else:
        journal_status = "unknown"

    return steps_out, waiting_for_person, last_failure, journal_status


def _format_summary(data):
    lines = []
    status = data["status"]
    release = data["release"]
    folder = data["plan_folder"] or DEFAULT_HOME_DISPLAY
    header = f"Rollout status: {status}"
    if release is not None:
        header += f" (release {release}, {folder})"
    elif data["plan_folder"]:
        header += f" ({folder})"
    lines.append(header)

    if status == "unknown":
        reasons = ", ".join(data["unknown_reasons"]) or "status cannot be confirmed"
        last_ev = data["last_known_event_at"] or "none recorded"
        lines.append(f"Why unknown: {reasons}. Last known event: {last_ev}.")

    if data["expires_at"] or data["stop_issue"] is not None:
        meta = []
        if data["expires_at"]:
            meta.append(f"plan expires {data['expires_at']}")
        if data["stop_issue"] is not None:
            meta.append(f"stop issue #{data['stop_issue']}")
        lines.append("Plan: " + ", ".join(meta) + ".")

    if data["current_step"]:
        c = data["current_step"]
        lines.append(("Last known step" if status == "unknown" else "Now") + f": {c['name']}, {c['state']}"
                     + (f" for {c['waits_for']}" if c["waits_for"] else "") + ".")

    if data["waiting_for_person"]:
        w = data["waiting_for_person"]
        img = w["image"] or "unknown image"
        lines.append(
            f"Waiting for a person: {w['step']} — paste {img} in {w['where']} (since {w['since'] or 'unknown'})."
        )

    if data["last_failure"]:
        f = data["last_failure"]
        who = f["step"] or "rollout"
        lines.append(
            f"Last failure: {who} at {f['at'] or 'unknown'} — {f['summary']}. "
            f"Way back: {f['way_back']}. Running after: {f['running_version']}."
        )

    if data["steps"]:
        step_parts = [
            f"{s['name']}: {s['state']}" + (f" ({s['last_event_at']})" if s["last_event_at"] else "")
            for s in data["steps"]
        ]
        lines.append("Steps: " + "; ".join(step_parts) + ".")

    loaded = "yes" if data["program_loaded"] is True else ("no" if data["program_loaded"] is False else "unknown")
    looked = data["last_looked_at"] or "unknown"
    age = human_age(data["answer_age_seconds"])
    lines.append(
        f"Freshness: answer age {age} (observed {data['observed_at']}); "
        f"rollout program loaded: {loaded}; last looked: {looked}."
    )
    return "\n".join(lines)


def read_status(home=None, clock=time.time, program_loaded_probe=default_program_loaded,
                stale_after=STALE_LOOKED_SECONDS):
    """Read rollout status from ~/.siteworthy-rollout without mutating anything."""
    now = float(clock())
    observed_at = utc_iso(now)
    root = default_home() if home is None else Path(home)
    probe = program_loaded_probe()
    loaded = True if probe in ("running", "failing") else probe

    unknown_reasons = []
    if loaded is False:
        unknown_reasons.append("rollout program is not loaded")
    elif loaded is None:
        unknown_reasons.append("rollout program state could not be checked")

    if root is None or not available(root):
        unknown_reasons.insert(0, "rollout folder not found")
        data = {
            "version": VERSION,
            "status": "unknown",
            "unknown_reasons": unknown_reasons,
            "release": None,
            "plan_folder": None,
            "expires_at": None,
            "stop_issue": None,
            "steps": [],
            "current_step": None,
            "waiting_for_person": None,
            "last_failure": None,
            "observed_at": observed_at,
            "answer_age_seconds": None,
            "last_known_event_at": None,
            "program_loaded": loaded,
            "last_looked_at": None,
            "last_looked_age_seconds": None,
            "read_only": True,
        }
        return data

    folder, folder_err = _select_folder(root)
    if folder is None:
        unknown_reasons.insert(0, folder_err or "no rollout found")
        last_looked_epoch = _last_looked_epoch(root, None, None)
        last_looked_at = utc_iso(last_looked_epoch) if last_looked_epoch is not None else None
        looked_age = max(0, int(now - last_looked_epoch)) if last_looked_epoch is not None else None
        return {
            "version": VERSION,
            "status": "unknown",
            "unknown_reasons": unknown_reasons,
            "release": None,
            "plan_folder": None,
            "expires_at": None,
            "stop_issue": None,
            "steps": [],
            "current_step": None,
            "waiting_for_person": None,
            "last_failure": None,
            "observed_at": observed_at,
            "answer_age_seconds": looked_age,
            "last_known_event_at": None,
            "program_loaded": loaded,
            "last_looked_at": last_looked_at,
            "last_looked_age_seconds": looked_age,
            "read_only": True,
        }

    plan_folder_display = f"{DEFAULT_HOME_DISPLAY}/{folder.name}"
    extra_paths = (str(root), str(root.parent))

    plan, plan_err = _read_plan(folder)
    if plan_err:
        unknown_reasons.append(plan_err)

    events, journal_ok, journal_err = _read_journal(folder)
    refusal = None
    if not any(e.get("event") in ("finished", "stopped") for e in events):
        refusal = _refusal(folder, bool(events) or journal_err == "unreadable journal", extra_paths)
        if refusal:
            events.append(refusal)
    ended = any(e.get("event") in ("finished", "stopped") for e in events)
    # A plan that was refused before its first step has no journal.
    if not journal_ok and not (refusal and journal_err == "missing journal"):
        unknown_reasons.append(journal_err or "unreadable journal")

    valid_event_epochs = [parse_utc(e.get("at")) for e in events]
    valid_event_epochs = [t for t in valid_event_epochs if t is not None]
    last_event_epoch = max(valid_event_epochs) if valid_event_epochs else None
    last_known_event_at = utc_iso(last_event_epoch) if last_event_epoch is not None else None

    last_looked_epoch = now if probe == "running" else _last_looked_epoch(root, folder, last_event_epoch)
    last_looked_at = utc_iso(last_looked_epoch) if last_looked_epoch is not None else None
    looked_age = max(0, int(now - last_looked_epoch)) if last_looked_epoch is not None else None

    if ended:
        pass  # the record is complete, and the launcher writes nothing after it
    elif probe == "failing":
        unknown_reasons.append("the last run of the rollout program ended with an error")
    elif last_looked_epoch is None:
        unknown_reasons.append("last check time is unknown")
    elif now - last_looked_epoch > stale_after:
        unknown_reasons.append(
            f"rollout program has not looked in {human_age(looked_age)} (Mac may have slept)"
        )

    steps_out, waiting_for_person, last_failure, journal_status = _compute_steps_and_state(
        folder, plan, events, extra_paths
    )
    current = None if ended else _current_step(steps_out, events, extra_paths)

    if unknown_reasons:
        status = "unknown"
    else:
        status = journal_status

    answer_age = looked_age
    if answer_age is None and last_event_epoch is not None:
        answer_age = max(0, int(now - last_event_epoch))

    return {
        "version": VERSION,
        "status": status,
        "unknown_reasons": unknown_reasons,
        "release": plan["release"] if plan else None,
        "plan_folder": plan_folder_display,
        "expires_at": plan["expires_at"] if plan else None,
        "stop_issue": plan["stop_issue"] if plan else None,
        "steps": steps_out,
        "current_step": current,
        "waiting_for_person": waiting_for_person,
        "last_failure": last_failure,
        "observed_at": observed_at,
        "answer_age_seconds": answer_age,
        "last_known_event_at": last_known_event_at,
        "program_loaded": loaded,
        "last_looked_at": last_looked_at,
        "last_looked_age_seconds": looked_age,
        "read_only": True,
    }


def validate_arguments(arguments):
    """rollout_status takes no arguments and never accepts approvals."""
    if arguments is None:
        return None
    if type(arguments) is not dict or not set(arguments.keys()) <= {"_meta"}:
        return "rollout_status takes no arguments, changes nothing, and accepts no approvals."
    return None


def call(arguments=None, *, home=None, clock=time.time, program_loaded_probe=default_program_loaded,
         stale_after=STALE_LOOKED_SECONDS):
    """MCP tools/call handler for rollout_status."""
    err = validate_arguments(arguments)
    if err is not None:
        return {
            "content": [{"type": "text", "text": err}],
            "structuredContent": {"version": VERSION, "status": "error", "error": err, "read_only": True},
            "isError": True,
        }
    data = read_status(home=home, clock=clock, program_loaded_probe=program_loaded_probe, stale_after=stale_after)
    return {
        "content": [{"type": "text", "text": _format_summary(data)}],
        "structuredContent": data,
        "isError": False,
    }

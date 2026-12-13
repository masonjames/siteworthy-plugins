"""List Siteworthy marketplace registrations for Claude Code and Codex (#800)."""
import json
import subprocess
import sys

REPO = "masonjames/siteworthy-plugins"
GIT_SOURCES = {REPO}
for prefix in ("https://github.com/", "git@github.com:", "ssh://git@github.com/"):
    GIT_SOURCES.update({prefix + REPO, prefix + REPO + ".git"})


def check(client):
    name = {"claude": "siteworthy-claude", "codex": "siteworthy-agents"}[client]
    scan_name = {"claude": "siteworthy-scan-claude", "codex": "siteworthy-scan-agents"}[client]
    try:
        result = subprocess.run([client, "plugin", "marketplace", "list", "--json"],
                                capture_output=True, check=True, timeout=30)
        rows = json.loads(result.stdout)
        if client == "codex":
            rows = rows["marketplaces"]
        if not isinstance(rows, list):
            raise ValueError
        matches = []
        for row in rows:
            label = row["name"]
            if not isinstance(label, str):
                raise ValueError
            if client == "codex":
                source = row.get("marketplaceSource") or {}
                published = source.get("sourceType") == "git" and source.get("source") in GIT_SOURCES
            else:
                published = ((row.get("source") == "github" and row.get("repo") == REPO)
                             or (row.get("source") == "git" and row.get("url") in GIT_SOURCES))
            # The standalone scanner has its own marketplace. A second copy
            # of the member repository still counts even under a scan label.
            if label == scan_name and not published:
                print(f"{client}: {ascii(label)} (separate scan registration, source unchecked)")
                continue
            if label.casefold().startswith("siteworthy") or published:
                matches.append((label, published))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        print(f"{client}: could not read registrations. Run {client} plugin marketplace list for details.")
        return False

    for label, published in matches:
        origin = REPO if published else "local or other source"
        print(f"{client}: {ascii(label)} ({origin})")
    if len(matches) != 1:
        print(f"{client}: found {len(matches)} Siteworthy member marketplaces. Expected one, named {name}.")
        return False
    if matches[0] != (name, True):
        print(f"{client}: expected {name} from {REPO}.")
        return False
    return True


if __name__ == "__main__":
    results = [check(client) for client in ("claude", "codex")]
    sys.exit(0 if all(results) else 1)

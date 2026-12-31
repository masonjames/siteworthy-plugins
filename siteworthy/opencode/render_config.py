"""Print the Siteworthy settings for an unpacked member kit."""
import argparse
import json
from pathlib import Path
import re
import stat
import unicodedata


def kit_path(value):
    if any(unicodedata.category(char) in {"Cc", "Cs"} for char in value):
        raise argparse.ArgumentTypeError("the kit path contains a control character or invalid Unicode")
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise argparse.ArgumentTypeError("use an absolute kit path without '..'")
    if "{env:" in value or "{file:" in value:
        raise argparse.ArgumentTypeError("the kit path contains an OpenCode substitution")
    return path


def kit_skills(kit):
    # Keep the original checks for standalone layouts, then include every
    # neutral skill the publisher recorded for this release.
    base = {"siteworthy-status", "siteworthy-care", "siteworthy-operation",
            "siteworthy-setup", "siteworthy-guardrails"}
    record = kit / "RELEASE.json"
    try:
        mode = record.lstat().st_mode
    except FileNotFoundError:
        return base
    if not stat.S_ISREG(mode):
        raise ValueError
    release = json.loads(record.read_text(encoding="utf-8"))
    names = release.get("skills") if isinstance(release, dict) else None
    if not isinstance(names, list) or not names or not all(
            isinstance(name, str) and re.fullmatch(r"siteworthy-[a-z0-9]+(?:-[a-z0-9]+)*", name)
            for name in names):
        raise ValueError
    return base.union(names)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--kit-dir", required=True, type=kit_path, help="absolute path to the unpacked kit")
    parser.add_argument("--format", choices=("v1", "v2"), default="v2", help="OpenCode format (default: v2)")
    parser.add_argument("--verify", action="store_true", help="check the launcher and the kit's neutral skill files")
    args = parser.parse_args(argv)

    launcher = args.kit_dir / "siteworthy/scripts/siteworthy-mcp"
    skills = args.kit_dir / "skills"
    if args.verify:
        try:
            if not launcher.is_file():
                parser.error("kit is missing siteworthy/scripts/siteworthy-mcp")
            for name in sorted(kit_skills(args.kit_dir)):
                if not (skills / name / "SKILL.md").is_file():
                    parser.error(f"kit is missing skills/{name}/SKILL.md")
        except (ValueError, RecursionError):
            parser.error("cannot read the skill list in RELEASE.json")
        except OSError:
            parser.error("cannot inspect the kit files")

    server = {"type": "local", "command": ["sh", str(launcher)]}
    servers = {"siteworthy": server}
    paths = [str(skills)]
    if args.format == "v2":
        server["codemode"] = False
        config = {"mcp": {"servers": servers}, "skills": paths}
    else:
        config = {"mcp": servers, "skills": {"paths": paths}}
    print(json.dumps({"$schema": "https://opencode.ai/config.json", **config}, indent=2))


if __name__ == "__main__":
    main()

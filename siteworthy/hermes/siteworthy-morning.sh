#!/bin/sh
set -eu
PATH=/usr/bin:/bin
LC_ALL=C
export PATH LC_ALL

fail() {
    printf 'siteworthy-morning: %s\n' "$1" >&2
    exit 2
}

# Resolve relative links from their containing directory, as siteworthy-mcp does.
case $0 in
    /*) script=$0 ;;
    */*) script=$(/bin/pwd -P)/$0 ;;
    *) fail 'run the script by its path' ;;
esac
cd / || fail 'cannot change to /'
links=0
while [ -L "$script" ]; do
    links=$((links + 1))
    [ "$links" -le 40 ] || fail 'cannot resolve script link'
    link=$(/usr/bin/readlink "$script") || fail 'cannot resolve script link'
    case $link in
        /*) script=$link ;;
        *) script=${script%/*}/$link ;;
    esac
done
root=$(cd -P "${script%/*}/.." && pwd -P) || fail 'cannot find plugin root'
launcher=$root/scripts/siteworthy-mcp
[ -f "$launcher" ] && [ -r "$launcher" ] || fail 'cannot read scripts/siteworthy-mcp'

umask 077
work=$(mktemp -d "${TMPDIR:-/tmp}/siteworthy-morning.XXXXXXXX") || fail 'cannot create temporary directory'
trap 'rm -rf "$work"' 0
trap 'exit 2' HUP INT TERM
note=$work/note
err=$work/err
# The launcher ships as a readable sh file. Bound capture even if it misbehaves.
status=0
(ulimit -f 16 && exec /bin/sh "$launcher" --summary) >"$note" 2>"$err" || status=$?
size=$(( $(wc -c <"$note") + $(wc -c <"$err") ))
[ "$size" -le 4096 ] || fail 'summary exceeds 4096 bytes'
grep -q '[^[:space:]]' "$note" "$err" || fail 'launcher returned no summary'

# Match the whole note. Comparing the reconstructed lines also checks the final
# newline and preserves the original bytes whenever the note is delivered.
if [ "$status" -eq 0 ] && [ ! -s "$err" ] && awk '
    function age(s) {
        if (s < 60) return s " s"
        if (s < 3600) return int(s / 60) " min"
        if (s < 86400) return int(s / 3600) " h " int(s % 3600 / 60) " min"
        return int(s / 86400) " d " int(s % 86400 / 3600) " h"
    }
    function fresh_snapshot(line,    fields, s) {
        split(line, fields, " ")
        if (fields[3] == "s") s = int(fields[2])
        else if (fields[3] == "min") s = int(fields[2]) * 60
        else if (fields[3] == "h") s = int(fields[2]) * 3600 + int(fields[4]) * 60
        else return line == "snapshot 1 d 0 h"
        return s >= 0 && s < 86400 && line == "snapshot " age(s)
    }
    NR == 1 {
        header = word = $0
        if (match(word, /^Siteworthy \([a-z0-9][a-z0-9-]*\): /) && RLENGTH <= length("Siteworthy (): ") + 63)
            word = "Siteworthy: " substr(word, RLENGTH + 1)
    }
    NR == 2 && word == "Siteworthy: ok" {
        seconds = $0
        sub(/^.*\(/, "", seconds)
        if (seconds !~ /^(0|[1-9][0-9]*) s\)$/) next
        seconds += 0
        detail = "Needs attention: 0 · not known: 0 · observed " age(seconds) " ago (" seconds " s)"
        quiet = seconds >= 0 && seconds <= 86400 && $0 == detail
    }
    NR == 2 && word == "Siteworthy: care ok" {
        detail = $0
        n = split(detail, p, / · /)
        if (!fresh_snapshot(p[1])) next
        split(p[2], care, " ")
        count = care[2]
        # A restore proof that aged out or failed is news even when every declared
        # check is fresh. One that was never made is not news every morning.
        quiet = ((n == 3 || n == 4 && p[4] ~ /^(server restore (proven|not proven|not known); )?([0-9]+ of [0-9]+ site restores proven|site restores not known)$/) && (p[3] == "source integrity verified" || p[3] == "server records read, not signed") &&
            count ~ /^[1-9][0-9]*$/ && count + 0 <= 1000000 && p[2] == "care " count " of " count " fresh")
    }
    END { if (NR == 2 && quiet) print header "\n" detail }
' "$note" | cmp -s - "$note"; then
    exit 0
fi

# A launcher failure is a printable diagnostic on stderr. A no-agent job
# delivers stdout on success, so hand that diagnostic to the chat verbatim.
if [ "$status" -eq 2 ] && [ ! -s "$note" ] && grep -q '^siteworthy-mcp: ' "$err"; then
    status=0
fi
cat "$note" "$err"
exit "$status"

#!/bin/sh
# Connect this computer to an agency's read-only Siteworthy reader.
#
#   sh connect.sh <invite file>
#   sh connect.sh --prepare-reader <server name> <server IPv4> <port> <member IPv4>
#   sh connect.sh --finish-reader <verified invite file>
#   sh connect.sh --use-club-key <verified Club invite file>
#   sh connect.sh --client opencode|hermes|dsh
#
# The invite comes from the person who looks after the server and holds no
# secret: the reader's address, port and public host key, and one line per
# site. This script makes a key for the reader if there is none, pins the
# host key, writes the SSH settings and one connection per site, and checks
# each site. Until a site answers, it records the site as waiting for its key
# and ends on a summary with the two lines to send back. It is safe to run again.
# See SETUP.md beside this file.
set -eu
umask 077
LC_ALL=C
export LC_ALL

stop() {
    printf 'connect: %s\n' "$1" >&2
    exit 2
}

if [ "${1-}" = --client ]; then
    [ "$#" -eq 2 ] || stop 'usage: sh connect.sh --client opencode|hermes|dsh'
    case $2 in
        opencode|hermes|dsh) ;;
        *) stop 'unknown client; choose opencode, hermes or dsh' ;;
    esac

    # Follow file links relative to their own directories, then let cd -P
    # resolve directory links. Prefix relative paths to avoid options and CDPATH.
    case $0 in
        /*) script=$0 ;;
        *) script=./$0 ;;
    esac
    links=0
    while [ -L "$script" ]; do
        links=$((links + 1))
        [ "$links" -le 40 ] || stop 'cannot resolve connect.sh link'
        # Preserve even a trailing newline in the target. Strip only the
        # newline from readlink and the dot that protected it.
        link=$(/usr/bin/readlink "$script" 2>/dev/null && printf .) || stop 'cannot resolve connect.sh link'
        link=${link%??}
        case $link in
            /*) script=$link ;;
            *) script=${script%/*}/$link ;;
        esac
    done
    cd -P "${script%/*}/." 2>/dev/null || stop 'cannot find the kit folder'
    kit=${PWD%/}
    # Emit literal strings in both formats. Also exclude markers that a
    # client could expand when loading its config, such as ${VAR} or {env:VAR}.
    case $kit in
        *[![:print:]]* | *'"'* | *"'"* | *'\'* | *'$'* | *'{'* | *'}'*)
            stop 'the kit path must use printable ASCII without quotes, backslashes, dollar signs or braces' ;;
    esac
    launcher=$kit/siteworthy/scripts/siteworthy-mcp
    [ -f "$launcher" ] || stop 'run connect.sh from the unpacked kit folder; the plugin is not beside it'

    case $2 in
        opencode)
            printf '{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "siteworthy": {
        "type": "local",
        "command": ["sh", "%s"],
        "codemode": false
      }
    }
  },
  "skills": ["%s/skills"]
}\n' "$launcher" "$kit"
            ;;
        hermes)
            printf 'mcp_servers:
  siteworthy:
    command: sh
    args: ["%s"]
    tools:
      include:
        - server_overview
        - container_list
        - image_list
        - volume_list
        - network_list
        - dokploy_projects
        - inventory_freshness
        - host_packages
        - care_status
        - selected_operation
        - care_events
        - incident_list
        - incident_get
        - receipts
        - site_list
        - site_get
        - care_timers
        - session_activity
        - dokploy_live
        - dokploy_live_service
        - dokploy_live_logs
        - history_sources
        - log_search
        - metric_history
        - ops_record
        - rollout_status\n' "$launcher"
            ;;
        dsh)
            printf '%s\n' "- insert:
    - id: siteworthy
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: siteworthy
        transport: stdio
        command: sh
        args: ['$launcher']"
            ;;
    esac
    exit 0
fi

action=setup
case ${1-} in
    --prepare-reader)
        [ "$#" -eq 5 ] || stop 'usage: sh connect.sh --prepare-reader NAME SERVER_IPV4 PORT MEMBER_IPV4'
        base=$(dirname -- "$0")/siteworthy
        helper=$base/claude/reader_invite.py
        [ -f "$helper" ] && [ -f "$base/scripts/siteworthy-mcp" ] || stop 'the connection kit is incomplete'
        python3 -I -B "$helper" prepare "$2" "$3" "$4" "$5" || exit 2
        printf '%s\n' 'Public key prepared locally. No server access was granted or checked.' \
            'Privately give the owner only the public line. Verify server --listen and member --tailnet independently.' \
            'Use --finish-reader only after verifying the invitation and reader host key with the owner.' >&2
        exit 0 ;;
    --use-club-key)
        [ "$#" -eq 2 ] || stop 'usage: sh connect.sh --use-club-key <verified Club invite file>'
        action=club
        shift ;;
    --finish-reader)
        [ "$#" -eq 2 ] || stop 'usage: sh connect.sh --finish-reader <verified invite file>'
        action=finish
        shift ;;
esac
[ "$#" -eq 1 ] || stop 'usage: sh connect.sh <invite file>'
invite=$1
[ -f "$invite" ] || stop 'the invite is not a file'
case ${HOME-} in
    *'"'* | *'
'*) stop 'HOME holds a quote or a line break' ;;
    /*) ;;
    *) stop 'HOME is not an absolute path' ;;
esac
command -v ssh >/dev/null 2>&1 && command -v ssh-keygen >/dev/null 2>&1 ||
    stop 'ssh and ssh-keygen are required'
launcher=$(dirname -- "$0")/siteworthy/scripts/siteworthy-mcp
[ -f "$launcher" ] || stop 'run connect.sh from the unpacked kit folder; the plugin is not beside it'

# The invite: one "reader <address> <port> ssh-ed25519 <key>" line and one
# "site <connection name> <account>" line per site. An optional "server <slug>"
# gives this server its own SSH identity, even if two servers use the same sites.
address='' port='' host_key='' names='' sites='' number=0 server=''
# Editors may add a UTF-8 byte order mark or save with CRLF. Only strip
# those at file and line boundaries, before the usual field checks.
bom=$(printf '\357\273\277')
cr=$(printf '\r')
while :; do
    if IFS= read -r line; then
        line=${line%"$cr"}
    elif [ -z "$line" ]; then
        break
    fi
    number=$((number + 1))
    if [ "$number" -eq 1 ]; then line=${line#"$bom"}; fi
    unclear="line $number of the invite is not understood"
    set -f
    # shellcheck disable=SC2086 # split the line into its words
    set -- $line
    set +f
    case ${1-} in
        '') ;;
        server)
            [ "$#" -eq 2 ] && [ -z "$server" ] && [ "${#2}" -le 63 ] || stop "$unclear"
            case $2 in [!a-z0-9]* | *[!a-z0-9-]*) stop "$unclear" ;; esac
            server=$2
            ;;
        reader)
            [ "$#" -eq 5 ] && [ -z "$address" ] && [ "$4" = ssh-ed25519 ] && [ "${#5}" -eq 68 ] || stop "$unclear"
            case $2 in [!A-Za-z0-9]* | *[!A-Za-z0-9.-]*) stop "$unclear" ;; esac
            case $3 in 0* | *[!0-9]* | ??????*) stop "$unclear" ;; esac
            case $5 in *[!A-Za-z0-9+/]*) stop "$unclear" ;; esac
            [ "$3" -le 65535 ] || stop "$unclear"
            address=$2 port=$3 host_key="$4 $5"
            ;;
        site)
            [ "$#" -eq 3 ] && [ "${#2}" -le 63 ] && [ "${#3}" -le 32 ] || stop "$unclear"
            case $2 in [!a-z0-9]* | *[!a-z0-9-]*) stop "$unclear" ;; esac
            case $3 in [!a-z0-9]* | *[!a-z0-9_-]*) stop "$unclear" ;; esac
            case " $names " in *" $2 "*) stop "$unclear" ;; esac
            names="$names $2" sites="$sites $2:$3"
            ;;
        *) stop "$unclear" ;;
    esac
done < "$invite"
[ -n "$address" ] && [ -n "$sites" ] || stop 'the invite needs one reader line and at least one site line'

helper=$(dirname -- "$launcher")/../claude/reader_invite.py
[ -f "$helper" ] || stop 'the connection kit is incomplete; use a matching kit and plugin'
key=siteworthy_agency_reader_ed25519
tailscale=$(command -v tailscale 2>/dev/null) || tailscale=/Applications/Tailscale.app/Contents/MacOS/Tailscale
mine=''
if [ "$action" = finish ]; then
    [ -n "$server" ] && [ "$sites" = " server:siteworthy-reader-only" ] ||
        stop 'finishing the reader requires a named invitation for the one reader-only account'
    mine=$("$tailscale" ip -4 2>/dev/null) || stop 'cannot confirm the local tailnet address'
    case $mine in '' | *[!0-9.]*) stop 'one local tailnet IPv4 address is required' ;; esac
fi
by_hand=''
if [ -n "$server" ]; then
    key=siteworthy_agency_reader_${server}_ed25519
    # A single target uses the server name. Prefix each site when there
    # are several. Never truncate away a distinction between two names.
    # shellcheck disable=SC2086 # validated site:account tokens only
    set -- $sites
    sites='' names=''
    for site do
        name=$server
        if [ "$#" -gt 1 ]; then name=$server-${site%%:*}; fi
        [ "${#name}" -le 63 ] || stop 'server and site together exceed 63 characters'
        names="$names $name" sites="$sites $name:${site#*:}"
    done
fi
# shellcheck disable=SC2086 # validated site:account tokens only
public=$(python3 -I -B "$helper" "$action" "$server" "$mine" "$address" "$port" "$host_key" $sites) || exit 2
club=no
if [ "$action" = club ] || { [ -z "$server" ] && [ "$sites" = "$names:siteworthy-club-reader" ]; }; then club=yes; fi
if [ -z "$server" ] && [ "$club" = no ] && [ -L "$HOME/.ssh/config" ]; then
    include="Include \"$HOME/.config/siteworthy/ssh-agency-reader.conf\""
    grep -Fxq -- "$include" "$HOME/.ssh/config" || by_hand=yes
fi

# The helper withholds the public line on an enrolled reader recheck.
# Do not suggest a replacement device address if that check fails.
if [ "$club" = no ] && [ -n "$public" ] && [ -z "$mine" ]; then
    mine=$("$tailscale" ip -4 2>/dev/null | head -n 1) || mine=''
fi
case $mine in '' | *[!0-9.]*) mine="(open Tailscale and copy this computer's address, it starts with 100.)" ;; esac

if [ -n "$by_hand" ]; then
    printf 'Your ~/.ssh/config is a link, so it was left alone. Add this as its first line:\n\n  %s\n\n' "$include"
fi

# Record failed checks without assuming why access is unconfirmed.
# A site that answers leaves the waiting record.
waiting='' count=0 listed=''
for name in $names; do
    count=$((count + 1))
    listed="$listed${listed:+, }$name"
    sh "$launcher" --check "$name" || waiting="$waiting${waiting:+
}$name"
done
python3 -I -B "$helper" waiting "$server" "$names" "$waiting" || exit 2
if [ -z "$waiting" ]; then
    printf '\nConnected. Install the plugin next; SETUP.md beside this script has the steps.\n'
    exit 0
fi
if [ "$club" = yes ]; then
    printf '%s\n' 'Club reader not confirmed. Check the verified invitation and the enrolled reader key before retrying.'
    exit 1
fi
if [ -z "$public" ]; then
    printf '\nThe reader did not confirm access. Keep the pin and key in place.\n'
    printf 'Verify the approved device and key with the owner before retrying the ordinary invite.\n'
    exit 1
fi
if [ "$count" -eq 1 ]; then
    sites="1 site: $listed"
else
    sites="$count sites: $listed"
fi

printf '\nNot connected yet. This check could not confirm access.\n\n'
printf 'Done on this computer:\n'
printf '  - A key for the reader, ~/.ssh/%s. Its private half stays here.\n' "$key"
printf "  - The server's identity, pinned, and a connection for %s.\n\n" "$sites"
printf 'Only if the server owner needs these two lines, send them privately.\n\n'
printf '  key: %s\n  address: %s\n\n' "$public" "$mine"
printf 'You can install the plugin now. See SETUP.md beside this script.\n'
printf 'Check the connection and access with the server owner, then run this command again.\n'
exit 1

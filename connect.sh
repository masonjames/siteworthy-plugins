#!/bin/sh
# Connect this computer to an agency's read-only Siteworthy reader.
#
#   sh connect.sh <invite file>
#
# The invite comes from the person who looks after the server and holds no
# secret: the reader's address, port and public host key, and one line per
# site. This script makes a key for the reader if there is none, pins the
# host key, writes the SSH settings and one connection per site, prints the
# two lines to send back, and checks each site. It is safe to run again.
# See README.md beside this file.
set -eu
umask 077
LC_ALL=C
export LC_ALL

stop() {
    printf 'connect: %s\n' "$1" >&2
    exit 2
}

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
launcher=$(dirname -- "$0")/siteworthy/bin/siteworthy-mcp
[ -f "$launcher" ] || stop 'run connect.sh from the unpacked kit folder; the plugin is not beside it'

# The invite: one "reader <address> <port> ssh-ed25519 <key>" line and one
# "site <connection name> <account>" line per site. Nothing else is accepted.
address='' port='' host_key='' names='' sites='' number=0
while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    unclear="line $number of the invite is not understood"
    set -f
    # shellcheck disable=SC2086 # split the line into its words
    set -- $line
    set +f
    case ${1-} in
        '') ;;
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

host=siteworthy-agency-reader
config=$HOME/.config/siteworthy
key=$HOME/.ssh/siteworthy_agency_reader_ed25519
settings=$config/ssh-agency-reader.conf
known=$config/known_hosts-agency-reader
include="Include \"$settings\""

connection() {
    printf 'host=%s\nuser=%s\nstate_dir=/var/lib/siteworthy\n' "$host" "$1"
}

# Refuse before writing anything: this script only replaces what it wrote.
if [ -e "$config/connection" ] || [ -L "$config/connection" ]; then
    stop 'this computer has a single connection file; move it to ~/.config/siteworthy/connections/<name> first'
fi
for site in $sites; do
    file=$config/connections/${site%%:*}
    if [ -e "$file" ] || [ -L "$file" ]; then
        [ -f "$file" ] && [ ! -L "$file" ] && [ "$(cat "$file")" = "$(connection "${site#*:}")" ] ||
            stop "connection ${site%%:*} already exists and is not from this invite; nothing written"
    fi
done

# put <file> <content>: replace the file only when its content differs.
put() {
    if [ -f "$1" ] && [ ! -L "$1" ] && [ "$(cat "$1")" = "$2" ]; then
        return
    fi
    printf '%s\n' "$2" > "$1.connect.$$"
    mv -f "$1.connect.$$" "$1"
}

mkdir -p "$HOME/.ssh" "$config/connections"
chmod 700 "$config" "$config/connections"  # the launcher refuses them otherwise
if [ ! -e "$key" ]; then
    ssh-keygen -q -t ed25519 -N '' -C '' -f "$key" >/dev/null
fi
public=$(ssh-keygen -y -P '' -f "$key" 2>/dev/null) || stop 'the reader key cannot be read without a passphrase'
set -f
# shellcheck disable=SC2086 # keep the key's type and body, drop any comment
set -- $public
set +f
[ "${1-}" = ssh-ed25519 ] || stop 'the reader key is not an ed25519 key'
public="$1 $2"

put "$known" "$host $host_key"
put "$settings" "# Written by connect.sh from the invite. Run it again to change this file.
Host $host
    HostName $address
    Port $port
    HostKeyAlias $host
    UserKnownHostsFile \"$known\"
    GlobalKnownHostsFile /dev/null
    StrictHostKeyChecking yes
    IdentityFile \"$key\"
    IdentitiesOnly yes
    IdentityAgent none"
for site in $sites; do
    put "$config/connections/${site%%:*}" "$(connection "${site#*:}")"
done
if [ ! -e "$config/current" ] && [ ! -L "$config/current" ]; then
    set -f
    # shellcheck disable=SC2086 # the first site named in the invite
    set -- $names
    set +f
    put "$config/current" "$1"
fi

# ssh reads the first value it finds, so the Include goes first in ~/.ssh/config.
by_hand=''
if [ -L "$HOME/.ssh/config" ]; then
    grep -Fxq -- "$include" "$HOME/.ssh/config" || by_hand=yes
elif [ ! -e "$HOME/.ssh/config" ]; then
    put "$HOME/.ssh/config" "$include"
elif ! grep -Fxq -- "$include" "$HOME/.ssh/config"; then
    put "$HOME/.ssh/config" "$include
$(cat "$HOME/.ssh/config")"
fi

tailscale=$(command -v tailscale 2>/dev/null) || tailscale=/Applications/Tailscale.app/Contents/MacOS/Tailscale
mine=$("$tailscale" ip -4 2>/dev/null | head -n 1) || mine=''
case $mine in '' | *[!0-9.]*) mine="(open Tailscale and copy this computer's address, it starts with 100.)" ;; esac

printf 'Send these two lines to the person who invited you:\n\n'
printf '  key: %s\n  address: %s\n\n' "$public" "$mine"
if [ -n "$by_hand" ]; then
    printf 'Your ~/.ssh/config is a link, so it was left alone. Add this as its first line:\n\n  %s\n\n' "$include"
fi

connected=yes
for name in $names; do
    sh "$launcher" --check "$name" || connected=''
done
if [ -n "$connected" ]; then
    printf '\nConnected. Install the plugin next; README.md beside this script has the steps.\n'
    exit 0
fi
printf '\nNot connected yet. If you have just sent the two lines, wait until you hear back,\n'
printf 'check that Tailscale is on, then run this again.\n'
exit 1

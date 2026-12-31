#!/bin/sh
# Siteworthy multi-client plugin installer.
#
# Usage:
#   curl -fsSL https://siteworthy.dev/install.sh | sh
#   sh scripts/install.sh [--yes] [--dry-run] [--clients LIST] [--include-upcoming]
#
# What this script does:
#   1. Checks which supported AI clients are installed on this Mac or Linux account.
#   2. Lists everything it found before changing anything.
#   3. Asks which ready clients to set up (all by default), unless --yes or --dry-run is given.
#   4. Prints each exact plugin command before running it against masonjames/siteworthy-plugins.
#   5. Skips marketplaces and plugins that are already installed, so running it again changes nothing.
#
# Source and docs: https://docs.siteworthy.dev/connect/

set -eu
LC_ALL=C
export LC_ALL

MARKETPLACE_REPO='masonjames/siteworthy-plugins'
CLAUDE_MARKETPLACE='siteworthy-claude'
CLAUDE_PLUGIN_CORE='siteworthy@siteworthy-claude'
CLAUDE_PLUGIN_CONSOLE='siteworthy-console@siteworthy-claude'
CODEX_MARKETPLACE='siteworthy-agents'
CODEX_PLUGIN='siteworthy@siteworthy-agents'
GEMINI_REPO_URL='https://github.com/masonjames/siteworthy-plugins'
ANTIGRAVITY_PLUGIN_URL='https://github.com/masonjames/siteworthy-plugins/tree/main/siteworthy'

INVITE_URL='https://siteworthy.dev/invite'
CONNECT_DOCS_URL='https://docs.siteworthy.dev/connect/'
INSTALL_INFO_URL='https://siteworthy.dev/install'

APPS_DIR=${SITEWORTHY_APPS_DIR:-/Applications}
TTY_PATH=${SITEWORTHY_TTY:-/dev/tty}

ASSUME_YES=0
DRY_RUN=0
INCLUDE_UPCOMING=0
CLIENTS_ARG=''

# Detection flags (0 = absent, 1 = present).
HAS_CLAUDE_CODE=0
HAS_CLAUDE_DESKTOP=0
HAS_CODEX=0
HAS_GEMINI=0
HAS_ANTIGRAVITY=0
HAS_OPENCODE=0

# Ready list (space-separated canonical IDs, in display order).
READY_CLIENTS=''
READY_COUNT=0

# Tracks Claude user-scope plugin state in this run ('' | 'ok' | 'failed').
CLAUDE_PLUGINS_STATUS=''
INSTALL_FAILED=0

stop() {
    printf 'siteworthy-install: %s\n' "$1" >&2
    exit 2
}

usage() {
    cat <<'EOF'
Siteworthy multi-client plugin installer

Usage:
  curl -fsSL https://siteworthy.dev/install.sh | sh
  sh install.sh [options]

Options:
  -y, --yes               Install into selected clients without prompting.
  -n, --dry-run           Show detected clients and exact commands without running them.
      --clients LIST      Comma-separated clients (claude-code, claude-desktop, codex,
                          gemini, antigravity, all, or none).
      --include-upcoming  Accepted for backward compatibility (Gemini CLI and
                          Antigravity are now ready by default).
  -h, --help              Show this help text.

Supported clients:
  Ready today:            Claude Code, Claude Desktop, Codex, Gemini CLI, Antigravity
  Coming with public kit: OpenCode

More details: https://docs.siteworthy.dev/connect/
EOF
}

print_beta_notice() {
    printf '\nYou need a beta invite to connect the plugin to an agency server.\n'
    printf '  Request an invite: %s\n' "$INVITE_URL"
    printf '  Connection steps:  %s\n' "$CONNECT_DOCS_URL"
}

# Only for a computer that has the plugin now.
print_first_question() {
    printf '\nNo invite is needed to check a public site. Start a new session and type:\n'
    printf '  Figaro, check my public site example.com\n'
    if ! node -e 'process.exit(parseInt(process.versions.node, 10) < 18 ? 1 : 0)' </dev/null >/dev/null 2>&1; then
        printf 'That check needs Node.js 18 or newer. Get it from https://nodejs.org first.\n'
    fi
}

trim() {
    _t=$1
    while :; do
        case $_t in
            ' '*|'	'*) _t=${_t#?} ;;
            *' '|*'	') _t=${_t%?} ;;
            *) break ;;
        esac
    done
    printf '%s' "$_t"
}

lower() {
    printf '%s' "$1" | tr 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' 'abcdefghijklmnopqrstuvwxyz'
}

client_label() {
    case $1 in
        claude-code) printf 'Claude Code' ;;
        claude-desktop) printf 'Claude Desktop' ;;
        codex) printf 'Codex' ;;
        gemini) printf 'Gemini CLI' ;;
        antigravity) printf 'Antigravity' ;;
        opencode) printf 'OpenCode' ;;
        *) printf '%s' "$1" ;;
    esac
}

normalize_client_name() {
    case $(lower "$1") in
        claude|claude-code|claudecode) printf 'claude-code' ;;
        claude-desktop|claudedesktop|desktop) printf 'claude-desktop' ;;
        codex|chatgpt|chatgpt-desktop) printf 'codex' ;;
        gemini|gemini-cli|geminicli) printf 'gemini' ;;
        antigravity|agy) printf 'antigravity' ;;
        opencode) printf 'opencode' ;;
        *) return 1 ;;
    esac
}

list_contains() {
    case " $1 " in
        *" $2 "*) return 0 ;;
        *) return 1 ;;
    esac
}

append_unique() {
    if [ -z "$1" ]; then
        printf '%s' "$2"
    elif list_contains "$1" "$2"; then
        printf '%s' "$1"
    else
        printf '%s %s' "$1" "$2"
    fi
}

# --- Client detection and idempotency checks ---
# Probe commands redirect stdin from /dev/null so child processes can never
# consume the script stream when invoked via curl ... | sh.
# JSON fields verified against Claude Code (`claude plugin list --json`) and
# Codex (`codex plugin list --marketplace siteworthy-agents --json`).

# Read each list once for the menu, including the two Claude entries sharing
# one account. A failed probe cannot be treated as an empty installation.
probe_claude() {
    CLAUDE_MARKETS=$(claude plugin marketplace list --json </dev/null 2>/dev/null) || return 1
    if claude_has_marketplace; then
        printf '%s\n' "$CLAUDE_MARKETS" | awk -v RS='}' '
          /"name"[[:space:]]*:[[:space:]]*"siteworthy-claude"/ &&
          /"source"[[:space:]]*:[[:space:]]*"github"/ &&
          /"repo"[[:space:]]*:[[:space:]]*"masonjames\/siteworthy-plugins"/ { found = 1 }
          END { exit !found }
        ' || return 1
    fi
    CLAUDE_PLUGINS=$(claude plugin list --json </dev/null 2>/dev/null) || return 1
    case $CLAUDE_MARKETS:$CLAUDE_PLUGINS in \[*\]:\[*\]) ;; *) return 1 ;; esac
    printf '%s\n' "$CLAUDE_PLUGINS" | awk -v RS='}' '
      /"id"[[:space:]]*:[[:space:]]*"siteworthy(-console)?@siteworthy-claude"/ &&
      /"enabled"[[:space:]]*:[[:space:]]*false/ { exit 1 }
    '
}

claude_has_marketplace() {
    printf '%s\n' "$CLAUDE_MARKETS" | grep -Eq '"name"[[:space:]]*:[[:space:]]*"'"$CLAUDE_MARKETPLACE"'"'
}

claude_has_plugin() {
    printf '%s\n' "$CLAUDE_PLUGINS" | grep -Eq '"id"[[:space:]]*:[[:space:]]*"'"$1"'"'
}

claude_all_installed() {
    claude_has_marketplace \
        && claude_has_plugin "$CLAUDE_PLUGIN_CORE" \
        && claude_has_plugin "$CLAUDE_PLUGIN_CONSOLE"
}

probe_codex() {
    CODEX_MARKETS=$(codex plugin marketplace list --json </dev/null 2>/dev/null) || return 1
    if codex_has_marketplace; then
        printf '%s\n' "$CODEX_MARKETS" | awk -v RS='}' '
          /"name"[[:space:]]*:[[:space:]]*"siteworthy-agents"/ &&
          /"sourceType"[[:space:]]*:[[:space:]]*"git"/ &&
          /"source"[[:space:]]*:[[:space:]]*"(https:\/\/github\.com\/)?masonjames\/siteworthy-plugins(\.git)?"/ { found = 1 }
          END { exit !found }
        ' || return 1
    fi
    # Without the marketplace, codex first downloads its whole public catalog and can hang.
    CODEX_PLUGINS=$(codex plugin list --marketplace "$CODEX_MARKETPLACE" --json </dev/null 2>/dev/null) || return 1
    case $CODEX_MARKETS:$CODEX_PLUGINS in *'"marketplaces"'*:*'"installed"'*) ;; *) return 1 ;; esac
    printf '%s\n' "$CODEX_PLUGINS" | awk -v RS='}' '
      /"pluginId"[[:space:]]*:[[:space:]]*"siteworthy@siteworthy-agents"/ &&
      /"enabled"[[:space:]]*:[[:space:]]*false/ { exit 1 }
    '
}

codex_has_marketplace() {
    printf '%s\n' "$CODEX_MARKETS" | grep -Eq '"name"[[:space:]]*:[[:space:]]*"'"$CODEX_MARKETPLACE"'"'
}

codex_has_plugin() {
    printf '%s\n' "$CODEX_PLUGINS" | grep -Eq '"pluginId"[[:space:]]*:[[:space:]]*"'"$CODEX_PLUGIN"'"'
}

codex_all_installed() {
    codex_has_marketplace && codex_has_plugin
}

gemini_all_installed() {
    # Gemini CLI prints this list to stderr.
    _out=$(gemini extensions list </dev/null 2>&1) || return 1
    printf '%s\n' "$_out" | grep -Eq '(^|[[:space:]:/"'"'"'])siteworthy([[:space:]@"'"'"':,]|$)'
}

probe_antigravity() {
    # Only a successful list can establish absence. Text output cannot
    # distinguish a disabled private adapter from one we can install.
    _plugins=$(agy plugin list --json </dev/null 2>/dev/null) || return 1
    # Recognize a list of flat plugin records using the POSIX tools already
    # required by the installer. Skip unfamiliar shapes instead of guessing.
    ANTIGRAVITY_STATE=$(printf '%s\n' "$_plugins" | awk '
        function token(  value) {
            sub(/^[ \t\r\n]*/, "", data)
            if (!match(data, /^("[^"\\[:cntrl:]]*"|true|false|null|-?(0|[1-9][0-9]*)|[][{}:,])/)) exit 1
            value = substr(data, 1, RLENGTH)
            data = substr(data, RLENGTH + 1)
            return value
        }
        { data = data $0 "\n" }
        END {
            if (token() != "[") exit 1
            sep = token()
            if (sep != "]") while (1) {
                if (sep != "{") exit 1
                row++
                name = enabled = ""
                do {
                    key = token()
                    if (key !~ /^"/ || seen[key] == row || token() != ":") exit 1
                    seen[key] = row
                    value = token()
                    # agy 1.6.4 lists skills, servers and hooks as arrays of names.
                    if (value == "[") {
                        value = token()
                        if (value != "]") while (1) {
                            if (value ~ /^[][{}:,]/) exit 1
                            value = token()
                            if (value == "]") break
                            if (value != ",") exit 1
                            value = token()
                        }
                    } else if (value ~ /^[][{}:,]/) exit 1
                    if (key == "\"name\"") name = value
                    if (key == "\"enabled\"") enabled = value
                    sep = token()
                } while (sep == ",")
                if (sep != "}" || name !~ /^".+"$/ || enabled !~ /^(true|false)$/) exit 1
                if (name == "\"siteworthy\"") {
                    if (found || enabled != "true") exit 1
                    found = 1
                }
                sep = token()
                if (sep == "]") break
                if (sep != ",") exit 1
                sep = token()
            }
            if (data !~ /^[ \t\r\n]*$/) exit 1
            print found ? "installed" : "absent"
        }
    ') || return 1
    case $ANTIGRAVITY_STATE in installed|absent) return 0 ;; *) return 1 ;; esac
}

antigravity_all_installed() {
    [ "$ANTIGRAVITY_STATE" = installed ]
}

client_blocked() {
    case $1 in
        claude-code|claude-desktop) [ "$CLAUDE_BLOCKED" -eq 1 ] ;;
        codex) [ "$CODEX_BLOCKED" -eq 1 ] ;;
        antigravity) [ "$ANTIGRAVITY_STATE" = blocked ] ;;
        *) return 1 ;;
    esac
}

client_is_installed() {
    if client_blocked "$1"; then return 1; fi
    case $1 in
        claude-code|claude-desktop) claude_all_installed ;;
        codex) codex_all_installed ;;
        gemini) gemini_all_installed ;;
        antigravity) antigravity_all_installed ;;
        *) return 1 ;;
    esac
}

detect_clients() {
    CLAUDE_BLOCKED=0
    CODEX_BLOCKED=0
    ANTIGRAVITY_STATE=''
    if command -v claude >/dev/null 2>&1; then
        HAS_CLAUDE_CODE=1
        probe_claude || CLAUDE_BLOCKED=1
    fi

    if [ "$OS_KIND" = macos ]; then
        if [ -d "$APPS_DIR/Claude.app" ] \
            || [ -d "$HOME/Applications/Claude.app" ] \
            || [ -d "$HOME/Library/Application Support/Claude" ]; then
            HAS_CLAUDE_DESKTOP=1
        fi
    else
        _xdg_cfg=${XDG_CONFIG_HOME:-"$HOME/.config"}
        if command -v claude-desktop >/dev/null 2>&1 || [ -d "$_xdg_cfg/Claude" ]; then
            HAS_CLAUDE_DESKTOP=1
        fi
    fi

    if command -v codex >/dev/null 2>&1; then
        HAS_CODEX=1
        probe_codex || CODEX_BLOCKED=1
    fi
    if command -v gemini >/dev/null 2>&1; then
        HAS_GEMINI=1
    fi
    if command -v agy >/dev/null 2>&1; then
        HAS_ANTIGRAVITY=1
        probe_antigravity || ANTIGRAVITY_STATE=blocked
    fi
    if command -v opencode >/dev/null 2>&1; then
        HAS_OPENCODE=1
    fi

    READY_CLIENTS=''
    READY_COUNT=0
    if [ "$HAS_CLAUDE_CODE" -eq 1 ]; then
        READY_CLIENTS=$(append_unique "$READY_CLIENTS" claude-code)
        READY_COUNT=$((READY_COUNT + 1))
    fi
    if [ "$HAS_CLAUDE_DESKTOP" -eq 1 ] && [ "$HAS_CLAUDE_CODE" -eq 1 ]; then
        READY_CLIENTS=$(append_unique "$READY_CLIENTS" claude-desktop)
        READY_COUNT=$((READY_COUNT + 1))
    fi
    if [ "$HAS_CODEX" -eq 1 ]; then
        READY_CLIENTS=$(append_unique "$READY_CLIENTS" codex)
        READY_COUNT=$((READY_COUNT + 1))
    fi
    if [ "$HAS_GEMINI" -eq 1 ]; then
        READY_CLIENTS=$(append_unique "$READY_CLIENTS" gemini)
        READY_COUNT=$((READY_COUNT + 1))
    fi
    if [ "$HAS_ANTIGRAVITY" -eq 1 ]; then
        READY_CLIENTS=$(append_unique "$READY_CLIENTS" antigravity)
        READY_COUNT=$((READY_COUNT + 1))
    fi
}

client_is_detected() {
    case $1 in
        claude-code) [ "$HAS_CLAUDE_CODE" -eq 1 ] ;;
        claude-desktop) [ "$HAS_CLAUDE_DESKTOP" -eq 1 ] ;;
        codex) [ "$HAS_CODEX" -eq 1 ] ;;
        gemini) [ "$HAS_GEMINI" -eq 1 ] ;;
        antigravity) [ "$HAS_ANTIGRAVITY" -eq 1 ] ;;
        opencode) [ "$HAS_OPENCODE" -eq 1 ] ;;
        *) return 1 ;;
    esac
}

any_client_detected() {
    [ "$HAS_CLAUDE_CODE" -eq 1 ] \
        || [ "$HAS_CLAUDE_DESKTOP" -eq 1 ] \
        || [ "$HAS_CODEX" -eq 1 ] \
        || [ "$HAS_GEMINI" -eq 1 ] \
        || [ "$HAS_ANTIGRAVITY" -eq 1 ] \
        || [ "$HAS_OPENCODE" -eq 1 ]
}

print_detected() {
    printf 'Siteworthy installer (%s)\n\n' "$OS_NAME"
    if ! any_client_detected; then
        printf 'No supported AI clients detected on this computer.\n'
        printf 'Supported clients: Claude Code, Claude Desktop, Codex, Gemini CLI, Antigravity\n'
        printf 'Coming with public kit: OpenCode\n'
        return
    fi

    printf 'Detected AI clients:\n'
    _idx=0
    for _cid in $READY_CLIENTS; do
        _idx=$((_idx + 1))
        _label=$(client_label "$_cid")
        if client_blocked "$_cid"; then
            printf '  %d. %-16s cannot verify the marketplace or plugins, will skip\n' "$_idx" "$_label"
        elif client_is_installed "$_cid"; then
            printf '  %d. %-16s ready (already installed)\n' "$_idx" "$_label"
        else
            printf '  %d. %-16s ready\n' "$_idx" "$_label"
        fi
    done

    if [ "$HAS_CLAUDE_DESKTOP" -eq 1 ] && [ "$HAS_CLAUDE_CODE" -eq 0 ]; then
        printf '  -  %-16s detected (requires claude CLI, or add %s in Claude Desktop Plugins)\n' \
            'Claude Desktop' "$MARKETPLACE_REPO"
    fi

    if [ "$HAS_OPENCODE" -eq 1 ]; then
        printf '  -  %-16s detected (public kit pending; see siteworthy.dev/install)\n' 'OpenCode'
    fi
}

# --- Prompt reading (handles both direct invocation and curl ... | sh) ---

is_piped_script() {
    case ${0##*/} in
        sh|dash|ash|bash|zsh|ksh|-sh|-dash|-ash|-bash|-zsh|-ksh) return 0 ;;
        *) return 1 ;;
    esac
}

# Reads one line into REPLY. Returns 0 on line read, 1 on EOF, 2 when no tty exists for piped script.
read_prompt_line() {
    printf '%s' "$1"
    REPLY=''
    if [ -t 0 ]; then
        IFS= read -r REPLY || return 1
        return 0
    fi
    if is_piped_script; then
        if [ -r "$TTY_PATH" ] && ( : <"$TTY_PATH" ) 2>/dev/null; then
            IFS= read -r REPLY <"$TTY_PATH" || return 1
            return 0
        fi
        printf '\n'
        return 2
    fi
    IFS= read -r REPLY || return 1
    return 0
}

# Resolve a user selection string (numbers and/or names) into SELECTED_CLIENTS.
# Sets SELECTED_CLIENTS='' when user picks "none". Returns 0 on success, 1 on invalid input.
resolve_selection() {
    _raw=$(trim "$1")
    _low=$(lower "$_raw")
    SELECTED_CLIENTS=''

    case $_low in
        ''|all|a|y|yes)
            SELECTED_CLIENTS=$READY_CLIENTS
            return 0
            ;;
        none|n|no|0|q|quit)
            SELECTED_CLIENTS=''
            return 0
            ;;
    esac

    _spaced=$(printf '%s' "$_raw" | tr ',' ' ')
    set -f
    # shellcheck disable=SC2086 # split normalized comma/space tokens
    set -- $_spaced
    set +f

    for _tok in "$@"; do
        _tok=$(trim "$_tok")
        [ -n "$_tok" ] || continue
        case $_tok in
            *[!0-9]*)
                if ! _cid=$(normalize_client_name "$_tok"); then
                    printf 'siteworthy-install: unknown client selection: %s\n' "$_tok" >&2
                    return 1
                fi
                if ! list_contains "$READY_CLIENTS" "$_cid"; then
                    if ! client_is_detected "$_cid"; then
                        printf 'siteworthy-install: client not detected on this computer: %s\n' "$_cid" >&2
                    elif [ "$_cid" = claude-desktop ] && [ "$HAS_CLAUDE_CODE" -eq 0 ]; then
                        printf 'siteworthy-install: Claude Desktop requires the claude CLI, or add %s in Claude Desktop Plugins\n' "$MARKETPLACE_REPO" >&2
                    else
                        printf 'siteworthy-install: %s public kit is pending (see %s)\n' "$(client_label "$_cid")" "$INSTALL_INFO_URL" >&2
                    fi
                    return 1
                fi
                SELECTED_CLIENTS=$(append_unique "$SELECTED_CLIENTS" "$_cid")
                ;;
            *)
                case $_tok in
                    0*|?????*)
                        printf 'siteworthy-install: selection out of range: %s\n' "$_tok" >&2
                        return 1
                        ;;
                esac
                if [ "$_tok" -lt 1 ] || [ "$_tok" -gt "$READY_COUNT" ]; then
                    printf 'siteworthy-install: selection out of range: %s\n' "$_tok" >&2
                    return 1
                fi
                _n=0
                for _rc in $READY_CLIENTS; do
                    _n=$((_n + 1))
                    if [ "$_n" -eq "$_tok" ]; then
                        SELECTED_CLIENTS=$(append_unique "$SELECTED_CLIENTS" "$_rc")
                        break
                    fi
                done
                ;;
        esac
    done

    if [ -z "$SELECTED_CLIENTS" ]; then
        printf 'siteworthy-install: no valid clients selected\n' >&2
        return 1
    fi
    return 0
}

# --- Execution helpers ---

run_cmd() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '  Would run: %s\n' "$*"
        return 0
    fi
    printf '  Running: %s\n' "$*"
    if "$@" </dev/null; then
        return 0
    else
        _rc=$?
        printf '  Command failed (exit %d): %s\n' "$_rc" "$*" >&2
        INSTALL_FAILED=1
        return "$_rc"
    fi
}

# Both entries call the Claude CLI. The desktop session needs its own check.
install_claude_plugins() {
    _target_label=$1
    if [ "$CLAUDE_PLUGINS_STATUS" = failed ]; then
        printf '%s: skipped because Claude user plugin setup failed above.\n' "$_target_label"
        return 1
    fi
    if [ "$CLAUDE_PLUGINS_STATUS" = ok ]; then
        printf '%s: same CLI steps as above. Restart %s and check /plugin in a Code session.\n' \
            "$_target_label" "$_target_label"
        return 0
    fi

    if claude_all_installed; then
        printf '%s: already installed (no changes).\n' "$_target_label"
        return 0
    fi

    printf '%s:\n' "$_target_label"
    if ! claude_has_marketplace; then
        if ! run_cmd claude plugin marketplace add "$MARKETPLACE_REPO"; then
            CLAUDE_PLUGINS_STATUS=failed
            return 1
        fi
    fi
    if ! claude_has_plugin "$CLAUDE_PLUGIN_CORE"; then
        if ! run_cmd claude plugin install "$CLAUDE_PLUGIN_CORE" --scope user; then
            CLAUDE_PLUGINS_STATUS=failed
            return 1
        fi
    fi
    if ! claude_has_plugin "$CLAUDE_PLUGIN_CONSOLE"; then
        if ! run_cmd claude plugin install "$CLAUDE_PLUGIN_CONSOLE" --scope user; then
            CLAUDE_PLUGINS_STATUS=failed
            return 1
        fi
    fi
    CLAUDE_PLUGINS_STATUS=ok
    if [ "$_target_label" = 'Claude Code' ]; then
        printf '  Start a new local claude session and type /siteworthy.\n'
    else
        printf '  Restart Claude Desktop and check /plugin in a Code session.\n'
    fi
    return 0
}

install_codex() {
    if codex_all_installed; then
        printf 'Codex: already installed (no changes).\n'
        return 0
    fi

    printf 'Codex:\n'
    if ! codex_has_marketplace; then
        run_cmd codex plugin marketplace add "$MARKETPLACE_REPO" || return 1
    fi
    if ! codex_has_plugin; then
        run_cmd codex plugin add "$CODEX_PLUGIN" || return 1
    fi
    printf '  Start a new Codex session. ChatGPT desktop is unverified.\n'
    return 0
}

install_gemini() {
    if gemini_all_installed; then
        printf 'Gemini CLI: already installed (no changes).\n'
        return 0
    fi

    printf 'Gemini CLI:\n'
    # Gemini CLI asks two things here: trust this folder, install this extension.
    # Choosing Gemini CLI answers the second. It runs from / and saves no trusted folder.
    ( cd / && export GEMINI_CLI_TRUST_WORKSPACE=true && run_cmd gemini extensions install "$GEMINI_REPO_URL" --consent ) ||
        { INSTALL_FAILED=1; return 1; }
    printf '  Start a new Gemini CLI session to load Siteworthy.\n'
    return 0
}

install_antigravity() {
    if antigravity_all_installed; then
        printf 'Antigravity: already installed (no changes).\n'
        return 0
    fi

    printf 'Antigravity:\n'
    run_cmd agy plugin install "$ANTIGRAVITY_PLUGIN_URL" || return 1
    printf '  Open Siteworthy from the Plugins panel or start a new session.\n'
    return 0
}

install_client() {
    # The user may have changed settings while the menu was open.
    if [ "$ASSUME_YES" -eq 0 ] && [ "$DRY_RUN" -eq 0 ] && ! client_blocked "$1"; then
        case $1 in
            claude-*) [ -n "$CLAUDE_PLUGINS_STATUS" ] || probe_claude || CLAUDE_BLOCKED=1 ;;
            codex) probe_codex || CODEX_BLOCKED=1 ;;
        esac
    fi
    # Other selected clients may have taken time to install even with --yes.
    if [ "$1" = antigravity ] && [ "$DRY_RUN" -eq 0 ] && [ "$ANTIGRAVITY_STATE" = absent ]; then
        probe_antigravity || ANTIGRAVITY_STATE=blocked
    fi
    if client_blocked "$1"; then
        INSTALL_FAILED=1
        if [ "$1" = antigravity ]; then
            printf 'Skipped Antigravity. Check agy plugin list --json for a disabled or duplicate Siteworthy plugin, a failed check or unsupported output. Your existing setup stays in place.\n' >&2
            return 1
        fi
        case $1 in claude-*) _cli=claude _only='' ;; *) _cli=codex _only=" --marketplace $CODEX_MARKETPLACE" ;; esac
        printf 'Skipped %s. Check %s plugin marketplace list --json and %s plugin list%s --json. Local kits and disabled plugins stay in place.\n' \
            "$(client_label "$1")" "$_cli" "$_cli" "$_only" >&2
        return 1
    fi
    case $1 in
        claude-code) install_claude_plugins 'Claude Code' ;;
        claude-desktop) install_claude_plugins 'Claude Desktop' ;;
        codex) install_codex ;;
        gemini) install_gemini ;;
        antigravity) install_antigravity ;;
        *) stop "unsupported client: $1" ;;
    esac
}

all_clients_already_installed() {
    for _cid in $1; do
        if ! client_is_installed "$_cid"; then
            return 1
        fi
    done
    if list_contains "$1" claude-code; then
        printf 'Start a new local claude session and type /siteworthy.\n'
    fi
    if list_contains "$1" claude-desktop; then
        printf 'Check /plugin in a Claude Desktop Code session.\n'
    fi
    if list_contains "$1" codex; then
        printf 'Start a new Codex session and ask "Open the Siteworthy console."\n'
    fi
    return 0
}

format_client_names() {
    _names=''
    for _cid in $1; do
        _lbl=$(client_label "$_cid")
        if [ -z "$_names" ]; then
            _names=$_lbl
        else
            _names="$_names, $_lbl"
        fi
    done
    printf '%s' "$_names"
}

# --- Main ---
# Wrap all execution in main() so piped curl | sh parses the full script before
# running any command, preventing truncated downloads or child stdin reads from
# cutting off execution.

main() {
    while [ "$#" -gt 0 ]; do
        case $1 in
            -y|--yes)
                ASSUME_YES=1
                shift
                ;;
            -n|--dry-run)
                DRY_RUN=1
                shift
                ;;
            --include-upcoming)
                INCLUDE_UPCOMING=1
                shift
                ;;
            --clients)
                [ "$#" -ge 2 ] || stop '--clients requires a value'
                [ -n "$(trim "$2")" ] || stop '--clients requires a value'
                CLIENTS_ARG=$2
                shift 2
                ;;
            --clients=*)
                CLIENTS_ARG=${1#--clients=}
                [ -n "$(trim "$CLIENTS_ARG")" ] || stop '--clients requires a value'
                shift
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            --)
                shift
                [ "$#" -eq 0 ] || stop "unexpected argument: $1"
                ;;
            *)
                stop "unknown option: $1 (run with --help for usage)"
                ;;
        esac
    done

    case ${HOME-} in
        /*) ;;
        *) stop 'HOME must be set to an absolute path' ;;
    esac

    UNAME_S=$(uname -s 2>/dev/null || printf unknown)
    case $UNAME_S in
        Darwin)
            OS_KIND=macos
            OS_NAME=macOS
            ;;
        Linux)
            OS_KIND=linux
            OS_NAME=Linux
            ;;
        MINGW*|MSYS*|CYGWIN*)
            stop 'Windows is not supported yet. Use macOS or Linux.'
            ;;
        *)
            OS_KIND=other
            OS_NAME=$UNAME_S
            ;;
    esac

    detect_clients
    print_detected

    if [ "$READY_COUNT" -eq 0 ]; then
        if [ -n "$CLIENTS_ARG" ]; then
            if [ "$(lower "$(trim "$CLIENTS_ARG")")" = none ]; then
                printf '\nNothing changed.\n'
                print_beta_notice
                exit 0
            fi
            resolve_selection "$CLIENTS_ARG" || exit 2
        fi
        printf '\nNo ready AI clients to set up today. Nothing changed.\n'
        print_beta_notice
        exit 0
    fi

    SELECTED_CLIENTS=''
    if [ -n "$CLIENTS_ARG" ]; then
        resolve_selection "$CLIENTS_ARG" || exit 2
        if [ -z "$SELECTED_CLIENTS" ]; then
            printf '\nNothing changed.\n'
            print_beta_notice
            exit 0
        fi
        if all_clients_already_installed "$SELECTED_CLIENTS"; then
            printf '\nSiteworthy is already installed for all selected clients. Nothing changed.\n'
            print_first_question
            print_beta_notice
            exit 0
        fi
        if [ "$ASSUME_YES" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
            printf '\n'
            _rc=0
            read_prompt_line "Set up Siteworthy for $(format_client_names "$SELECTED_CLIENTS")? [Y/n]: " || _rc=$?
            if [ "$_rc" -eq 2 ]; then
                printf 'No interactive terminal available. Nothing changed.\n' >&2
                printf 'Re-run with --yes to confirm non-interactively.\n' >&2
                exit 1
            fi
            if [ "$_rc" -ne 0 ]; then
                printf '\nNo confirmation received. Nothing changed.\n'
                print_beta_notice
                exit 0
            fi
            case $(lower "$(trim "$REPLY")") in
                ''|y|yes) ;;
                n|no|none|q|quit)
                    printf 'Nothing changed.\n'
                    print_beta_notice
                    exit 0
                    ;;
                *)
                    stop "unexpected response: $REPLY"
                    ;;
            esac
        fi
    else
        if all_clients_already_installed "$READY_CLIENTS"; then
            printf '\nSiteworthy is already installed for all detected ready clients. Nothing changed.\n'
            print_first_question
            print_beta_notice
            exit 0
        fi

        if [ "$ASSUME_YES" -eq 1 ] || [ "$DRY_RUN" -eq 1 ]; then
            SELECTED_CLIENTS=$READY_CLIENTS
        else
            printf '\n'
            _rc=0
            read_prompt_line 'Clients to set up (all, comma-separated numbers or names, or none) [all]: ' || _rc=$?
            if [ "$_rc" -eq 2 ]; then
                printf 'No interactive terminal available. Nothing changed.\n' >&2
                printf 'Re-run with --yes to install all ready clients, or --clients <list> --yes.\n' >&2
                exit 1
            fi
            if [ "$_rc" -ne 0 ]; then
                printf '\nNo selection received. Nothing changed.\n'
                print_beta_notice
                exit 0
            fi
            resolve_selection "$REPLY" || exit 2
            if [ -z "$SELECTED_CLIENTS" ]; then
                printf 'Nothing changed.\n'
                print_beta_notice
                exit 0
            fi
        fi
    fi

    if [ "$DRY_RUN" -eq 1 ]; then
        printf '\nDry run: no changes will be made.\n\n'
    else
        printf '\n'
    fi

    _ready=0
    for _cid in $SELECTED_CLIENTS; do
        if install_client "$_cid"; then _ready=1; fi
    done

    if [ "$_ready" -eq 1 ] && [ "$DRY_RUN" -eq 0 ]; then print_first_question; fi
    print_beta_notice

    if [ "$INSTALL_FAILED" -ne 0 ]; then
        exit 1
    fi
    exit 0
}

main "$@"

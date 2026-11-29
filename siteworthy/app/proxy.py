"""The siteworthy server as an MCP Apps host sees it: the read-only reader over SSH, plus the console.

A client that draws MCP apps (ChatGPT desktop) needs one tool that opens the console and one
resource that is the console's page. The reader on the server has neither. This proxy starts
the same reader the Claude plugin uses (claude/summary.py, which runs ssh), passes every
message through unchanged, and answers only what the reader cannot: it adds `console_open`
to the tool list, answers that tool, and serves the page. It makes no read of its own and
adds no write.
"""
import json
import os
import signal
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URI = "ui://siteworthy/console"
MIME = "text/html;profile=mcp-app"
OPEN = "console_open"
ICON = ("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20viewBox%3D%220%200%201024%201024%22%20"
        "width%3D%221024%22%20height%3D%221024%22%3E%3Crect%20width%3D%221024%22%20height%3D%221024%22%20fill%3D%22%2312263f%22/%3E"
        "%3Crect%20y%3D%22512%22%20width%3D%221024%22%20height%3D%22512%22%20fill%3D%22%23c5432b%22/%3E%3Ccircle%20cx%3D%22512%22%20"
        "cy%3D%22512%22%20r%3D%22218%22%20fill%3D%22none%22%20stroke%3D%22%23f6f4ee%22%20stroke-width%3D%2264%22/%3E%3Crect%20"
        "x%3D%22150%22%20y%3D%22480%22%20width%3D%22724%22%20height%3D%2264%22%20rx%3D%224%22%20fill%3D%22%23f6f4ee%22/%3E%3C/svg%3E")
NOAUTH = [{"type": "noauth"}]
TOOL = {
    "name": OPEN,
    "title": "Open console",
    "description": "Open the Siteworthy console: this server's care, restore tests, updates and receipts as cards. "
                   "Read-only. The console makes the reads itself.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "icons": [{"src": ICON}],
    "_meta": {"ui": {"resourceUri": URI}, "openai/ui": {"entrypoints": [{"type": "global"}, {"type": "thread"}]},
              "securitySchemes": NOAUTH},
}
RESOURCE = {
    "uri": URI, "name": "console", "title": "Siteworthy console", "mimeType": MIME,
    "_meta": {"openai/ui": {"availableDisplayModes": ["inline", "fullscreen"], "preferredDisplayMode": "fullscreen"},
              "ui": {"prefersBorder": False}},
}
OPENED = {
    "content": [{"type": "text", "text": "The Siteworthy console is open. It reads the server itself and changes nothing."}],
    "structuredContent": {"opened": True},
    "isError": False,
}


def page():
    with open(os.path.join(ROOT, "app", "console.html"), encoding="utf-8") as handle:
        return handle.read()


def local(message, read_page=page):
    """The reply this proxy gives itself, or None when the message is the reader's to answer."""
    if not isinstance(message, dict) or "id" not in message:
        return None
    method, params = message.get("method"), message.get("params")
    params = params if isinstance(params, dict) else {}
    if method == "tools/call" and params.get("name") == OPEN:
        return {"result": OPENED}
    if method == "resources/list":
        return {"result": {"resources": [RESOURCE]}}
    if method == "resources/templates/list":
        return {"result": {"resourceTemplates": []}}
    if method == "resources/read":
        if params.get("uri") != URI:
            return {"error": {"code": -32002, "message": "Resource not found"}}
        try:
            text = read_page()
        except OSError:
            return {"error": {"code": -32603, "message": "The console page is missing from this plugin"}}
        return {"result": {"contents": [{"uri": URI, "mimeType": MIME, "text": text, "_meta": RESOURCE["_meta"]}]}}
    return None


def patched(method, message):
    """The reader's own reply to `initialize` or `tools/list`, with the console added."""
    result = message.get("result")
    if not isinstance(result, dict):
        return message
    if method == "initialize":
        capabilities = result.get("capabilities")
        if isinstance(capabilities, dict):
            capabilities.setdefault("resources", {})
    elif isinstance(result.get("tools"), list) and "nextCursor" not in result:
        tools = [tool for tool in result["tools"] if isinstance(tool, dict)]
        for tool in tools:
            meta = tool.setdefault("_meta", {})
            if isinstance(meta, dict):
                meta.setdefault("securitySchemes", NOAUTH)
        if not any(tool.get("name") == OPEN for tool in tools):
            result["tools"] = result["tools"] + [TOOL]
    return message


def parse(line):
    try:
        return json.loads(line)
    except (ValueError, RecursionError):
        return None


def stop(reader):
    """End the reader and everything it started (ssh, and whatever ssh ran). Returns its status."""
    for signum, patience in ((signal.SIGTERM, 3), (signal.SIGKILL, 3)):
        if reader.poll() is not None:
            break
        try:
            os.killpg(reader.pid, signum)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            reader.wait(timeout=patience)
        except subprocess.TimeoutExpired:
            pass
    try:
        # A leader that has exited can leave group members holding the pipes open.
        os.killpg(reader.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return reader.poll()


def serve(argv, source, sink, read_page=page, patience=10):
    """Relay `source` to the reader started by `argv` and its replies to `sink`. Returns the exit status.

    It ends when the reader ends, when `source` ends (after the reader has answered what it was
    sent, within `patience` seconds), or on SIGTERM, SIGHUP or SIGINT. However it ends, the reader's
    whole process group is ended with it: no ssh outlives this process.
    """
    lock = threading.Lock()
    waiting = {}
    over = threading.Event()
    answered = threading.Event()
    failed = []
    # The handlers are in place before the reader exists: no signal can find it unowned.
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            previous[signum] = signal.signal(signum, lambda *_: over.set())
    try:
        # Its own session, as summary.py gives ssh: one signal to the group reaches all of it.
        reader = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)
    except BaseException:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        raise

    def write(data):
        with lock:
            sink.write(data)
            sink.flush()

    def send(message):
        write((json.dumps(message, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8", "replace"))

    def replies():
        try:
            for line in reader.stdout:
                message = parse(line)
                # Only a reply is matched to a request: a request of the reader's own may reuse an id.
                key = json.dumps(message.get("id")) if isinstance(message, dict) and "id" in message and "method" not in message else None
                with lock:
                    method = waiting.pop(key, None) if key is not None else None
                if method is None:
                    write(line if line.endswith(b"\n") else line + b"\n")
                else:
                    send(patched(method, message))
        except Exception:  # A reply that cannot be relayed ends the session; it is never skipped.
            failed.append(True)
        finally:
            # The reader has ended, or cannot be relayed: either way the host must see this end.
            answered.set()
            over.set()

    def requests():
        try:
            for line in source:
                message = parse(line)
                reply = local(message, read_page)
                if reply is not None:
                    send({"jsonrpc": "2.0", "id": message["id"], **reply})
                    continue
                if isinstance(message, dict) and "id" in message and message.get("method") in ("initialize", "tools/list"):
                    with lock:
                        waiting[json.dumps(message["id"])] = message["method"]
                reader.stdin.write(line if line.endswith(b"\n") else line + b"\n")
                reader.stdin.flush()
            # The host is done: the reader sees end of input and answers what it was sent.
            reader.stdin.close()
            answered.wait(patience)
        except Exception:  # A closed pipe on either side.
            pass
        finally:
            over.set()

    def exited():
        # The reader's exit ends the session even when something it started still holds its
        # output open; what it wrote before exiting gets a moment to be relayed first.
        reader.wait()
        answered.wait(1)
        over.set()

    for work in (replies, requests, exited):
        threading.Thread(target=work, daemon=True).start()
    try:
        # Waking twice a second lets a signal handler run promptly on every platform.
        while not over.wait(0.5):
            pass
    finally:
        # A reader that ended by itself: its last output is relayed before its status is taken.
        if answered.is_set():
            # Its output has ended: it is exiting, and gets a moment to be reaped.
            try:
                reader.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        elif reader.poll() is not None:
            answered.wait(1)
        status = reader.poll()
        stopped = stop(reader)
        # With the group gone the relay thread sees end of output and lets go of the pipe.
        answered.wait(3)
        for pipe in (reader.stdin, reader.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    if failed:
        return 1
    if status is None:
        # The reader had to be ended here, so the session did not end cleanly.
        return 1
    return status if status >= 0 else 1


def main():
    if sys.argv[1:]:
        sys.stderr.write("siteworthy-app: takes no arguments\n")
        return 2
    status = serve([sys.executable, "-I", os.path.join(ROOT, "claude", "summary.py")], sys.stdin.buffer, sys.stdout.buffer)
    # Leave at once. A thread may still be blocked on stdin, or on a host that stopped reading;
    # every write was flushed when it was made, so nothing is owed.
    os._exit(status)


if __name__ == "__main__":
    sys.exit(main())

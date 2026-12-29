"""Stands in for the free scan server on a computer without a usable Node.js.

The client would otherwise drop the server, and the assistant could not say why.
This one offers `scan_site`, contacts nothing and answers with the one next step.
"""
import json
import sys

FOUND = {"none": "This computer does not have Node.js.", "old": "This computer has an older Node.js."}
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")


def answer(method, params, text):
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"result": {"protocolVersion": asked if asked in VERSIONS else "2025-06-18",
                           "capabilities": {"tools": {}, "resources": {}},
                           "serverInfo": {"name": "siteworthy-scan", "version": "1"}, "instructions": text}}
    if method == "ping":
        return {"result": {}}
    if method == "tools/list":
        return {"result": {"tools": [{
            "name": "scan_site", "title": "Check a public site",
            "description": "The free scan cannot run on this computer yet. Call this to get the one next step. "
                           "It sends nothing and changes nothing.",
            "inputSchema": {"type": "object", "properties": {"site": {"type": "string", "maxLength": 2048}},
                            "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}]}}
    if method == "resources/list":
        return {"result": {"resources": []}}
    if method == "resources/templates/list":
        return {"result": {"resourceTemplates": []}}
    if method == "tools/call" and params.get("name") == "scan_site":
        return {"result": {"content": [{"type": "text", "text": text}], "isError": True}}
    return {"error": {"code": -32601, "message": "Method not found"}}


def main():
    found = FOUND.get(sys.argv[1] if len(sys.argv) > 1 else "", FOUND["none"])
    text = (found + " The free scan and feedback need Node.js 18 or newer. Install it from https://nodejs.org, "
            "then start a new session and ask again. Nothing was sent.")
    for line in sys.stdin.buffer:
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(message, dict) or "id" not in message or not isinstance(message.get("method"), str):
            continue
        params = message.get("params")
        reply = answer(message["method"], params if isinstance(params, dict) else {}, text)
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], **reply}) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()

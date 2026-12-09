"""Run and supervise two persistent Luna threads; all writable inputs are synthetic."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from time import monotonic
from types import ModuleType
import argparse
import json
import re
import subprocess
import sys
import tomllib

from portable.engine import Ref, Store, Text
from . import workload as work

MODEL = "gpt-6-luna"
EFFORT = "low"
SIBLING = "69a493f"
BASE = "95dae7be46bc7f6fa3c59122dbd6cc6341e1df39"
TARGET = 3600
TURN_TIMEOUT = 120
TURN_TOOLS = 10
ARM_TOOLS = 1600
MODEL_STEPS = 1600
INPUT_LIMIT = 15_000_000
UNCACHED_LIMIT = 2_000_000
OUTPUT_LIMIT = 150_000
KEYS = ("inputTokens", "cachedInputTokens", "outputTokens", "reasoningOutputTokens")
RETAIN = {"userMessage", "agentMessage", "dynamicToolCall", "contextCompaction", "modelSwitch"}


def stamp():
    return datetime.now(timezone.utc).isoformat()


def record(path, event):
    with path.open("a", encoding="utf-8") as stream:
        stream.write(work.dump(event) + "\n")


def tool(name, description, properties, required):
    return {
        "type": "function", "name": name, "description": description,
        "inputSchema": {
            "type": "object", "properties": properties, "required": required,
            "additionalProperties": False,
        },
    }


TOOLS = [
    tool("read_ticket", "Read this turn's input file.", {}, []),
    tool("read_policies", "Read requested canonical policy documents from the fixture store.",
         {"scopes": {"type": "array", "minItems": 1, "maxItems": 4, "uniqueItems": True,
                     "items": {"type": "string", "enum": list(work.DOCS[:4])}}}, ["scopes"]),
    tool("submit_artifact", "Write the current ticket's completed JSON object to its artifact file.",
         {"artifact": {"type": "object"},
          "acknowledgements": {"type": "array", "maxItems": 4, "items": {"type": "string"}}},
         ["artifact"]),
]


def load_adapter():
    commit = subprocess.check_output(["git", "rev-parse", SIBLING], text=True).strip()
    hashes = {}
    for name in ("active_delivery", "active_codex"):
        relative = f"portable/{name}.py"
        source = subprocess.check_output(["git", "show", f"{commit}:{relative}"])
        hashes[relative] = sha256(source).hexdigest()
        mod = ModuleType(f"portable.{name}")
        mod.__file__ = str(Path(relative).resolve())
        sys.modules[mod.__name__] = mod
        exec(compile(source, f"{commit}:{relative}", "exec"), mod.__dict__)
    return sys.modules["portable.active_codex"], commit, hashes


def codex_command():
    # Disable configured local servers without reading their commands, URLs, or credentials into logs.
    config = Path.home() / ".codex" / "config.toml"
    names = tomllib.loads(config.read_text()).get("mcp_servers", {}) if config.exists() else {}
    command = [
        "codex", "app-server", "--disable", "plugins", "--disable", "hooks",
        "--disable", "memories", "--disable", "shell_tool", "--disable", "remote_plugin",
        "-c", "project_doc_max_bytes=0", "-c", 'web_search="disabled"',
    ]
    for name in names:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError("Unexpected configured connector name")
        command.extend(["-c", f"mcp_servers.{name}.enabled=false"])
    return command


class Transport:
    def __init__(self, command, cwd):
        self.process = subprocess.Popen(
            command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1,
        )
        self.inbox = Queue()
        self.serial = 0
        Thread(target=self.receive, daemon=True).start()

    def receive(self):
        for line in self.process.stdout:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue
        self.inbox.put(None)

    def send(self, obj):
        self.process.stdin.write(work.dump(obj) + "\n")
        self.process.stdin.flush()

    def request(self, method, params):
        self.serial += 1
        self.send({"id": self.serial, "method": method, "params": params})
        return self.serial

    def get(self, deadline):
        try:
            event = self.inbox.get(timeout=max(0, deadline - monotonic()))
        except Empty as exc:
            raise TimeoutError("app-server notification deadline") from exc
        if event is None:
            raise RuntimeError("app-server closed stdout")
        return event

    def response(self, method, params):
        serial = self.request(method, params)
        deadline = monotonic() + 30
        while (event := self.get(deadline)).get("id") != serial or "method" in event:
            if "id" in event and "method" in event:
                self.send({"id": event["id"], "error": {"code": -32601, "message": "Unsupported request"}})
        if "error" in event:
            raise RuntimeError(event["error"]["message"])
        return event["result"]

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


class Arm:
    def __init__(self, root, name, tickets, adapter):
        self.root = root / name
        self.root.mkdir()
        (self.root / "artifacts").mkdir()
        self.name = name
        self.tickets = tickets
        self.adapter = adapter
        self.store = Store(self.root / "policies.sqlite")
        self.revisions = dict.fromkeys(work.DOCS, 1)
        for scope, block_id in work.IDS.items():
            self.store.create_block(block_id, work.dump(work.profile(scope)))
        for scope in work.DOCS:
            ref = Ref(work.IDS["north"], 1) if scope == "archive" else Ref(work.IDS[scope])
            self.store.create_document(scope, [Text(f"Canonical policy scope: {scope}\n"), ref])
        self.delivery = adapter.ActiveDelivery(self.store)
        self.usage = dict.fromkeys(KEYS, 0)
        self.steps = 0
        self.tool_calls = 0
        self.active = 0.0
        self.completed = 0
        self.attempted = 0
        self.reason = None
        self.index = 0

    def log(self, file, **event):
        record(self.root / f"{file}.jsonl", {"at": stamp(), **event})

    def artifact(self, index):
        return self.root / "artifacts" / f"{index:03}.json"

    def source_change(self, index):
        scopes = work.changes(index)
        if not scopes:
            return
        previous = self.artifact(index)
        before = work.score(previous, work.ticket(index), self.revisions)
        edits = []
        for scope in scopes:
            view = self.store.open(scope)
            old = work.dump(work.profile(scope, self.revisions[scope]))
            new_revision = self.revisions[scope] + 1
            new = work.dump(work.profile(scope, new_revision))
            saved = self.store.save(view.token, view.text.replace(old, new, 1), f"{scope}-{new_revision}")
            if self.store.read_block(work.IDS[scope]) != (new_revision, new):
                raise RuntimeError("Published source does not match the frozen feed")
            self.revisions[scope] = new_revision
            edits.append({"scope": scope, "previous_body": old, "body": new, "saved": asdict(saved)})
        after = work.score(previous, work.ticket(index), self.revisions)
        self.log("source", after_ticket=index, edits=edits, before=before, after=after,
                 revisions=dict(self.revisions))

    def correction(self):
        if self.name == "baseline":
            return ""
        result = self.adapter.handle(
            self.delivery, {"hook_event_name": "UserPromptSubmit", "session_id": self.thread_id},
        )
        if not result:
            return ""
        original = result["hookSpecificOutput"]["additionalContext"]
        body = original.split("\nAfter incorporating these corrections, acknowledge this batch with: ")[0]
        delivered = ("Automatic source correction (experiment driver transport)\n" + body
                     + "\nWhen using this correction, put its token in submit_artifact acknowledgements.")
        self.log("delivery", ticket=self.index, original=original, prompt_context=delivered)
        return delivered

    def use_tool(self, args):
        name, payload = args["tool"], args["arguments"]
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object arguments")
        frames = {}
        acknowledgements = []
        if name == "read_ticket":
            texts = [(self.tickets / f"{self.index:03}.json").read_text()]
        elif name == "read_policies":
            scopes = payload["scopes"]
            if (not isinstance(scopes, list) or not 1 <= len(scopes) <= 4
                    or any(s not in work.DOCS[:4] for s in scopes) or len(set(scopes)) != len(scopes)):
                raise ValueError("Use one to four distinct documented policy scopes")
            frames = {scope: self.adapter.read_frame(self.store, scope) for scope in scopes}
            texts = list(frames.values())
        elif name == "submit_artifact":
            artifact = payload["artifact"]
            body = work.dump(artifact) + "\n"
            acknowledgements = payload.get("acknowledgements", [])
            if not isinstance(artifact, dict) or len(body.encode()) > 8000:
                raise ValueError("Expected an artifact JSON object of at most 8000 bytes")
            if (not isinstance(acknowledgements, list) or len(acknowledgements) > 4
                    or any(not isinstance(t, str) or not self.adapter.TOKEN.fullmatch(t)
                           for t in acknowledgements)):
                raise ValueError("Invalid opaque acknowledgement list")
            path = self.artifact(self.index)
            with path.open("x", encoding="utf-8") as output:
                output.write(body)
            texts = [f"Recorded artifact {path.name} sha256 {sha256(body.encode()).hexdigest()}"]
        else:
            raise ValueError("Only the three fixture file tools are supported")
        return texts, frames, acknowledgements

    def initialize(self, rpc):
        rpc.response("initialize", {
            "clientInfo": {"name": "gb-continuous-pilot", "version": "0.1"},
            "capabilities": {"experimentalApi": True},
        })
        rpc.send({"method": "initialized"})
        started = rpc.response("thread/start", {
            "cwd": str(self.root), "model": MODEL, "allowProviderModelFallback": False,
            "ephemeral": True, "sandbox": "read-only", "approvalPolicy": "never",
            "baseInstructions": work.INSTRUCTIONS,
            "config": {"model_context_window": 24576, "model_auto_compact_token_limit": 16000},
            "dynamicTools": TOOLS,
        })
        if started["model"] != MODEL:
            raise RuntimeError("Unexpected app-server model")
        self.thread_id = started["thread"]["id"]
        self.log("thread", thread_id=self.thread_id, model=MODEL, effort=EFFORT)

    def limit(self):
        if self.tool_calls >= ARM_TOOLS:
            return "file-call cap"
        if self.steps >= MODEL_STEPS:
            return "provider-step threshold"
        if self.usage["inputTokens"] >= INPUT_LIMIT:
            return "gross input-token threshold"
        if self.usage["inputTokens"] - self.usage["cachedInputTokens"] >= UNCACHED_LIMIT:
            return "uncached input-token threshold"
        if self.usage["outputTokens"] >= OUTPUT_LIMIT:
            return "output-token threshold"
        return None

    def turn(self, rpc):
        corrections = self.correction()
        prompt = f"Ticket {self.index:03}. Read, resolve, and submit this ticket."
        if corrections:
            prompt += "\n\n" + corrections
        prior_usage = dict(self.usage)
        self.attempted += 1
        self.log("dispatch", ticket=self.index, prompt=prompt, revisions=dict(self.revisions))
        started = monotonic()
        request = rpc.request("turn/start", {
            "threadId": self.thread_id, "effort": EFFORT,
            "input": [{"type": "text", "text": prompt}],
        })
        deadline = started + TURN_TIMEOUT
        turn_id = None
        terminal = None
        interruption = None
        fault = None
        admitted = 0
        pending_tools = {}
        try:
            while terminal is None:
                try:
                    event = rpc.get(deadline)
                except TimeoutError:
                    if interruption or not turn_id:
                        raise
                    interruption = "turn deadline"
                    rpc.request("turn/interrupt", {"threadId": self.thread_id, "turnId": turn_id})
                    deadline = monotonic() + 8
                    continue
                method = event.get("method")
                params = event.get("params", {})
                if event.get("id") == request and not method:
                    if "error" in event:
                        raise RuntimeError(event["error"]["message"])
                    turn_id = event["result"]["turn"]["id"]
                elif method == "turn/started":
                    turn_id = params["turn"]["id"]
                elif method == "item/tool/call":
                    if params.get("threadId") != self.thread_id or params.get("turnId") != turn_id:
                        raise RuntimeError("File tool request outside the active thread and turn")
                    try:
                        if interruption or admitted >= TURN_TOOLS or self.tool_calls >= ARM_TOOLS:
                            raise ValueError("File call ceiling reached")
                        admitted += 1
                        self.tool_calls += 1
                        texts, frames, tokens = self.use_tool(params)
                        result = {"success": True, "contentItems": [
                            {"type": "inputText", "text": value} for value in texts
                        ]}
                        pending_tools[params["callId"]] = (result["contentItems"], frames, tokens)
                    except (ValueError, KeyError, TypeError, FileExistsError) as exc:
                        result = {"success": False, "errorMessage": str(exc)}
                    self.log("tools", ticket=self.index, params=params, response=result)
                    rpc.send({"id": event["id"], "result": result})
                elif method == "item/completed":
                    item = params["item"]
                    if item["type"] in RETAIN:
                        self.log("model", ticket=self.index, item=item)
                    delivered = pending_tools.pop(item["id"], None)
                    if delivered and item.get("success") and item.get("contentItems") == delivered[0]:
                        _, frames, tokens = delivered
                        observed = {scope: self.delivery.observe(self.thread_id, frame, document=scope)
                                    for scope, frame in frames.items()}
                        acked = self.delivery.acknowledge(self.thread_id, tokens) if tokens else 0
                        self.log("observation", ticket=self.index, tool_id=item["id"],
                                 observed=observed, acknowledgement_tokens=tokens, advances=acked)
                elif method == "thread/tokenUsage/updated":
                    total = {key: params["tokenUsage"]["total"][key] for key in KEYS}
                    if any(total[key] < self.usage[key] for key in KEYS):
                        raise RuntimeError("Nonmonotonic provider token totals")
                    if total != self.usage:
                        self.steps += 1
                    self.usage = total
                    self.log("usage", ticket=self.index, telemetry=params)
                elif method == "turn/completed":
                    terminal = params["turn"]
                elif method and "rateLimits" in method:
                    limits = params.get("rateLimits") or {}
                    fields = ("limitId", "rateLimitReachedType", "spendControlReached")
                    notice = {key: limits[key] for key in fields if key in limits}
                    self.log("provider", ticket=self.index, method=method, params=notice)
                elif method == "error":
                    self.log("provider", ticket=self.index, method=method, params=params)
                elif "id" in event and method:
                    raise RuntimeError(f"Unexpected app-server request: {method}")
                limit = self.limit()
                if not limit and admitted >= TURN_TOOLS:
                    limit = "per-turn file-call cap"
                if limit and turn_id and not terminal and not interruption:
                    interruption = limit
                    rpc.request("turn/interrupt", {"threadId": self.thread_id, "turnId": turn_id})
                    deadline = monotonic() + 8
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            fault = f"{type(exc).__name__}: {exc}"
        elapsed = monotonic() - started
        self.active += elapsed
        status = terminal["status"] if terminal else "missing_terminal"
        if status == "completed":
            self.completed += 1
        usage_delta = {key: self.usage[key] - prior_usage[key] for key in KEYS}
        result = work.score(self.artifact(self.index), work.ticket(self.index), self.revisions)
        self.log("turns", ticket=self.index, turn_id=turn_id, status=status, elapsed=round(elapsed, 6),
                 active_seconds=round(self.active, 6), error=fault or (terminal or {}).get("error"),
                 interruption=interruption, usage=usage_delta, score=result,
                 artifact_exists=self.artifact(self.index).exists(), admitted=admitted)
        if fault or status != "completed" or interruption:
            self.reason = interruption or fault or f"provider turn {status}"
        elif not usage_delta["inputTokens"]:
            self.reason = "missing per-turn input usage"

    def run(self, command, limit):
        rpc = None
        try:
            rpc = Transport(command, self.root)
            self.initialize(rpc)
            for index in range(1, limit + 1):
                self.index = index
                self.turn(rpc)
                if self.reason:
                    break
                self.source_change(self.completed)
                self.reason = self.limit()
                if self.reason:
                    break
                if self.active >= TARGET:
                    self.reason = "active-time target"
                    break
            self.reason = self.reason or "ticket-bank exhaustion"
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            self.reason = f"{type(exc).__name__}: {exc}"
        finally:
            if rpc:
                rpc.close()
        result = {"arm": self.name, "reason": self.reason, "attempted": self.attempted,
                  "completed": self.completed, "active_seconds": round(self.active, 6),
                  "usage": self.usage, "observed_steps": self.steps, "admitted_file_calls": self.tool_calls}
        self.log("end", **result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--smoke", action="store_true", help="Unscored seven-ticket infrastructure check")
    args = parser.parse_args()
    root = args.directory.resolve()
    adapter, source, hashes = load_adapter()
    command = codex_command()
    root.mkdir()
    tickets = root / "tickets"
    work.initialize_files(tickets)
    manifest = {
        "started_at": stamp(), "base": BASE, "implementation": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True).strip(),
        "delivery_commit": source, "delivery_hashes": hashes, "model": MODEL, "effort": EFFORT,
        "codex_version": subprocess.check_output(["codex", "--version"], text=True).strip(),
        "unscored_smoke": args.smoke,
        "bank_sha256": sha256(b"".join(path.read_bytes() for path in sorted(tickets.iterdir()))).hexdigest(),
        "count": work.COUNT, "target_active_seconds": TARGET, "turn_timeout": TURN_TIMEOUT,
        "arm_tool_cap": ARM_TOOLS, "turn_tool_cap": TURN_TOOLS, "model_step_threshold": MODEL_STEPS,
        "input_threshold": INPUT_LIMIT, "uncached_input_threshold": UNCACHED_LIMIT,
        "output_threshold": OUTPUT_LIMIT,
    }
    (root / "manifest.json").write_text(work.dump(manifest) + "\n")
    participants = [Arm(root, name, tickets, adapter) for name in ("baseline", "corrections")]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(arm.run, command, 7 if args.smoke else work.COUNT) for arm in participants]
        outcomes = [future.result() for future in futures]
    (root / "end.json").write_text(work.dump(outcomes) + "\n")
    print(json.dumps(outcomes, indent=2))


if __name__ == "__main__":
    main()

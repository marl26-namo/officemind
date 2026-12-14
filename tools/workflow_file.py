#!/usr/bin/env python3
"""Command-line helper for OfficeMind workflow (.flow) files.

The app and the AI use the same format: a JSON document with ``nodes`` and
``edges`` (see ``app/services/flows.py``). This script can write a file from a
plain JSON plan, show the format, and check a file before it is used.

Examples::

    python tools/workflow_file.py show
    python tools/workflow_file.py new --name "Daily brief" --agent ag_sec --out daily.json
    python tools/workflow_file.py plan plan.json --name "Daily brief" --out daily.json
    python tools/workflow_file.py check daily.json

A ``.flow`` file inside a project is encrypted; this helper works on the plain
JSON form, and the app saves the encrypted file after it checks the format.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services import flows, workflow_ai  # noqa: E402

SAMPLE = {
    "format": flows.FLOW_FORMAT,
    "version": flows.FLOW_VERSION,
    "id": "wf_example",
    "name": "Daily brief",
    "status": "draft",
    "trigger": "schedule",
    "links": {"organisation_id": "org_1", "agent_id": "ag_sec", "employee_id": "",
              "agent": {"name": "Secretary Agent", "position": "Secretary"}},
    "nodes": [
        {"id": "n_01", "type": "schedule", "name": "Every morning", "subtitle": "Daily 08:00",
         "trigger": True, "x": -430.0, "y": 0.0, "config": {}},
        {"id": "n_02", "type": "ai_agent", "name": "Plan the day", "subtitle": "AI · Secretary",
         "trigger": False, "x": -170.0, "y": 0.0, "config": {"agent_id": "ag_sec"}},
    ],
    "edges": [{"id": "e_01", "from": "n_01", "port": 0, "to": "n_02"}],
    "stats": {"runs": 0, "last_run": ""},
    "created": "2026-01-01T00:00:00+00:00",
    "modified": "2026-01-01T00:00:00+00:00",
}


def _read(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write(path: str, flow: dict) -> None:
    Path(path).write_text(json.dumps(flow, indent=2), encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Create and check OfficeMind workflow files.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("show", help="print the JSON shape of a .flow file")

    new = sub.add_parser("new", help="write an empty workflow file")
    new.add_argument("--name", required=True)
    new.add_argument("--agent", default="")
    new.add_argument("--trigger", default="manual")
    new.add_argument("--out", required=True)

    plan = sub.add_parser("plan", help="turn a plain AI plan (JSON) into a workflow file")
    plan.add_argument("file")
    plan.add_argument("--name", default="")
    plan.add_argument("--agent", default="")
    plan.add_argument("--out", required=True)

    check = sub.add_parser("check", help="check that a workflow file is valid")
    check.add_argument("file")

    args = parser.parse_args(argv)
    try:
        if args.command == "show":
            print(json.dumps(SAMPLE, indent=2))
        elif args.command == "new":
            flow = flows.new_flow(args.name, agent_id=args.agent, trigger=args.trigger)
            _write(args.out, flows.validate(flow))
            print(f"OK {args.out}: {len(flow['nodes'])} nodes, {len(flow['edges'])} edges")
        elif args.command == "plan":
            data = _read(args.file)
            raw = data.get("plan") if isinstance(data.get("plan"), dict) else data
            flow = workflow_ai.plan_to_flow(raw, name=args.name, agent_id=args.agent)
            _write(args.out, flow)
            print(f"OK {args.out}: {len(flow['nodes'])} nodes, {len(flow['edges'])} edges")
        else:
            flow = flows.validate(_read(args.file))
            print(f"OK {len(flow['nodes'])} nodes, {len(flow['edges'])} edges, "
                  f"trigger {flow.get('trigger') or 'none'}")
    except (ValueError, KeyError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

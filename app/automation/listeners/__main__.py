"""Run the automation service alone, without the editor.

    python -m app.automation.listeners <workspace folder> [--host 0.0.0.0] [--port 8766]

The workspace password comes from ``OFFICEMIND_PASSWORD``, or it is asked for once.
The service keeps running until Ctrl+C. Use ``--once`` to make one round (the clock
and every poller) and exit, which is useful for a cron job or a test.

A Raspberry Pi starts this at boot with a systemd unit::

    [Service]
    ExecStart=/usr/bin/python3 -m app.automation.listeners /home/pi/OfficeMind/FDH
    Restart=always
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run OfficeMind workflows by event.")
    parser.add_argument("workspace", help="the workspace folder to run")
    parser.add_argument("--host", default="127.0.0.1",
                        help="address the webhook server listens on (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8766, help="webhook port")
    parser.add_argument("--workers", type=int, default=2, help="how many workflows run at once")
    parser.add_argument("--no-webhooks", action="store_true", help="do not open the HTTP port")
    parser.add_argument("--once", action="store_true", help="one round, then exit")
    parser.add_argument("--status", action="store_true", help="print the status and exit")
    args = parser.parse_args(argv)

    from ...services.workspace import Workspace
    from .service import AutomationService

    password = os.environ.get("OFFICEMIND_PASSWORD") or getpass.getpass(
        "Workspace password: ")
    try:
        workspace = Workspace.open(Path(args.workspace), password)
    except Exception as exc:                 # noqa: BLE001 - shown in one line
        print(f"The workspace was not opened: {exc}", file=sys.stderr)
        return 2

    service = AutomationService(workspace, host=args.host, port=args.port,
                                workers=args.workers, webhooks=not args.no_webhooks)
    if args.status:
        service.registry.refresh()
        print(json.dumps(service.status(), indent=2))
        return 0
    service.start()
    print(f"OfficeMind automation is running for {workspace.name}.")
    status = service.status()
    if status["webhooks"]["running"]:
        print(f"Webhooks: {status['webhooks']['address']}")
    print(f"{status['counts']['active']} active trigger(s) of {status['counts']['triggers']}.")
    if args.once:
        print(json.dumps(service.tick(), indent=2, default=str))
        service.stop()
        return 0
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Stopping…")
    finally:
        service.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

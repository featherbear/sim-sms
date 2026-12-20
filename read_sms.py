#!/usr/bin/env python3
"""Read SMS messages from a supported LTE router.

Model-agnostic front end over the drivers in the `routers` package. Pick a
device with --model; each driver returns the same normalized Message objects.

Usage:
  DWR_HOST=... DWR_PASSWORD=... python3 read_sms.py
  python3 read_sms.py --model dlink-dwr500v --host <ip> --password ... --json
  python3 read_sms.py --list-models

Stdlib only.
"""

import argparse
import json
import os
import sys

from routers import RouterError, available_models, driver_table, get_driver

DEFAULT_MODEL = "dlink-dwr500v"


def main():
    ap = argparse.ArgumentParser(description="Read a router's SMS inbox")
    ap.add_argument("--model", default=os.environ.get("ROUTER_MODEL", DEFAULT_MODEL),
                    help=f"router model (default {DEFAULT_MODEL}); see --list-models")
    ap.add_argument("--host", default=os.environ.get("DWR_HOST"),
                    help="router IP or hostname (or set DWR_HOST)")
    ap.add_argument("--user", default=os.environ.get("DWR_USER"),
                    help="admin username (defaults to the driver's own default)")
    ap.add_argument("--password", default=os.environ.get("DWR_PASSWORD"),
                    help="router password (or set DWR_PASSWORD)")
    ap.add_argument("--json", action="store_true", help="print messages as JSON")
    ap.add_argument("--raw", action="store_true",
                    help="with --json, also include each message's raw provider fields")
    ap.add_argument("--list-models", action="store_true",
                    help="list supported router models and exit")
    args = ap.parse_args()

    if args.list_models:
        for model, desc in driver_table():
            print(f"{model:20}  {desc}")
        return 0

    try:
        driver_cls = get_driver(args.model)
    except RouterError as e:
        ap.error(str(e))

    if not args.host:
        ap.error("host required: pass --host or set DWR_HOST")
    if not args.password:
        ap.error("password required: pass --password or set DWR_PASSWORD")

    router = driver_cls(args.host, args.user, args.password)
    try:
        router.login()
        messages = router.inbox()
    except NotImplementedError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except RouterError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        router.close()

    if args.json:
        out = [m.to_dict(include_raw=args.raw) for m in messages]
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    if not messages:
        print("Inbox is empty.")
        return 0

    for i, m in enumerate(messages, 1):
        when = f"  {m.timestamp.isoformat()}" if m.timestamp else ""
        print(f"#{i}  from {m.sender or '?'}{when}  (id {m.message_id})")
        print(f"    {m.content}")
        print()
    print(f"{len(messages)} message(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

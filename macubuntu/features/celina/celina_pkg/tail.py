"""Read or follow Celina's best-effort JSONL event mirror."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import time
from typing import TextIO
import sys

from .events import event_path


def print_line(line: str, output: TextIO, filter_value: str | None = None) -> None:
    try:
        event = json.loads(line)
        payload = event["payload"]
        if not isinstance(payload, dict):
            return
        if filter_value and not (
            payload.get("stage") == filter_value or event["type"] == f"pipeline.{filter_value}"
        ):
            return
        stamp = datetime.fromtimestamp(float(event["timestamp"])).strftime("%H:%M:%S.%f")[:-3]
        print(
            f"{stamp}  {event['type']}  {json.dumps(payload, ensure_ascii=False)}",
            file=output,
            flush=True,
        )
    except (ValueError, TypeError, KeyError, OverflowError):
        return


def tail(
    path: Path,
    *,
    follow: bool = False,
    filter_value: str | None = None,
    output: TextIO | None = None,
) -> None:
    output = output or sys.stdout
    stream = None
    try:
        while True:
            if stream is None:
                try:
                    stream = path.open(encoding="utf-8")
                except FileNotFoundError:
                    if not follow:
                        return
                    time.sleep(0.2)
                    continue
            position = stream.tell()
            line = stream.readline()
            if line:
                if line.endswith("\n"):
                    print_line(line, output, filter_value)
                else:
                    # A writer may still be appending the remainder of this record.
                    stream.seek(position)
                    if not follow:
                        return
                    time.sleep(0.2)
                continue
            if not follow:
                return
            try:
                if (
                    path.stat().st_ino != os.fstat(stream.fileno()).st_ino
                    or path.stat().st_size < stream.tell()
                ):
                    stream.close()
                    stream = None
                    continue
            except FileNotFoundError:
                pass
            time.sleep(0.2)
    finally:
        if stream is not None:
            stream.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-f", "--follow", action="store_true")
    parser.add_argument("--filter", help="Filter by stage=VALUE (or pipeline event type)")
    parser.add_argument("--file", type=Path, default=event_path())
    args = parser.parse_args(argv)
    if args.filter and not args.filter.startswith("stage="):
        parser.error("--filter must use stage=VALUE")
    try:
        tail(args.file, follow=args.follow, filter_value=args.filter[6:] if args.filter else None)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

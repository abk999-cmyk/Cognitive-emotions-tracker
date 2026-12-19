"""Run the tracker: ``python -m tracker [--port 8765] [--db data/tracker.db]``."""

from __future__ import annotations

import argparse
import logging

import uvicorn

from .server import ROOT, create_app


def main() -> None:
    p = argparse.ArgumentParser(description="Cognitive Emotions Tracker v2 (local only)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--db", default=str(ROOT / "data" / "tracker.db"))
    p.add_argument("--log-level", default="info")
    args = p.parse_args()
    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_app(args.db, port=args.port)
    # 127.0.0.1 only: never reachable from the network.
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level=args.log_level, ws_max_size=4 * 1024 * 1024)


if __name__ == "__main__":
    main()

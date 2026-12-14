"""``python -m lii_controller [--once]``"""

from __future__ import annotations

import argparse
import json
import logging
import os

from .controller import Controller, build_client


def main() -> None:
    parser = argparse.ArgumentParser(description="LII independent incident response controller")
    parser.add_argument("--once", action="store_true", help="reconcile once and print the report")
    parser.add_argument("--interval", type=float, default=float(os.getenv("LII_CONTROLLER_INTERVAL", "3")))
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LII_LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(levelname)s %(message)s")
    controller = Controller(build_client())
    if args.once:
        print(json.dumps(controller.reconcile_once(), indent=2))
    else:
        controller.run_forever(args.interval)


if __name__ == "__main__":
    main()

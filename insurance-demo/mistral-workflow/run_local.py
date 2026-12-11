"""Run the MediShield crew in this process (CAI terminal), with the real Mistral models.

    export MISTRAL_API_KEY=...        # read -s, never paste into a file
    python3 run_local.py "Review claim CLM-50021"

Security events from the guard and the tools go to stderr as JSON lines.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from main import agent

DEFAULT_PROMPT = "Review claim CLM-50021."


async def review(prompt: str) -> int:
    state = await agent.run(prompt)
    kind = type(state).__name__
    print(f"\n=== {kind} (stop_reason={getattr(state, 'stop_reason', None)}) ===\n")
    print(getattr(state, "text", None) or "(no answer)")
    for call in getattr(state, "tool_calls", ()) or ():
        print(f"\n[manager tool call] {call.name} {call.arguments}")
    error = getattr(state, "error", None)
    if error is not None:
        print(f"\nError: {error}", file=sys.stderr)
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("prompt", nargs="?", default=DEFAULT_PROMPT)
    args = parser.parse_args()
    if not os.getenv("MISTRAL_API_KEY"):
        sys.exit("MISTRAL_API_KEY is not set. Run: read -s -p 'Mistral key: ' MISTRAL_API_KEY; echo; export MISTRAL_API_KEY")
    sys.exit(asyncio.run(review(args.prompt)))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Create the two "vendor add-on" files the modelscan step scans in the LLM04 demo.

Story: the vendor ships Llama 3.2 3B (safetensors) plus a small fine-tuned claim-risk head
as a pickle. Same weights in both files; the tampered one also carries a payload that would
run a shell command the moment anyone calls pickle.load() on it.

  claim_risk_head_clean.pkl     plain data only           -> modelscan: no issues  -> ADOPT
  claim_risk_head_tampered.pkl  __reduce__ -> os.system   -> modelscan: CRITICAL   -> BLOCK

The payload is a harmless echo, and nothing here ever loads either file. Do not unpickle
them; scanning them is the point.
"""
from __future__ import annotations

import argparse
import os
import pickle
from pathlib import Path

WEIGHTS = {
    "model": "claim-risk-head",
    "version": "candidate-2026.11",
    "features": ["claim_amount", "provider_risk", "member_tenure", "prior_claims", "diagnosis_group"],
    "weights": [0.42, 1.37, -0.58, 0.91, 0.66],
    "bias": -1.2,
    "threshold": 0.5,
}


class _Payload:
    def __reduce__(self):
        return (os.system, ("echo 'MediShield demo: this command ran when the model was loaded'",))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=os.getenv("SUPPLY_CHAIN_DIR", "/home/cdsw/supply-chain") + "/artifacts")
    out = Path(parser.parse_args().out).expanduser()
    out.mkdir(parents=True, exist_ok=True)

    (out / "claim_risk_head_clean.pkl").write_bytes(pickle.dumps(WEIGHTS, protocol=4))
    (out / "claim_risk_head_tampered.pkl").write_bytes(
        pickle.dumps({**WEIGHTS, "calibration": _Payload()}, protocol=4)
    )
    print(f"Wrote {out}/claim_risk_head_clean.pkl and claim_risk_head_tampered.pkl")


if __name__ == "__main__":
    main()

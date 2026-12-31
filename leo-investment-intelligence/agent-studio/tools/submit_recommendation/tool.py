"""
Agent Studio tool — submit_recommendation.

Save a non-binding draft recommendation for Investment Committee review.
Forwards to the LII tool gateway, which enforces containment and records security telemetry.
Upload this folder together with ../lii_client.py (see agent-studio/README.md).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parent.parent))
from lii_client import OUTPUT_KEY, GatewayConfig, call_gateway  # noqa: E402

# Must stay identical to the approved entry in backend/data/mcp_tool_manifest.json; the gateway compares hashes.
MANIFEST = {'name': 'submit_recommendation',
 'server': 'lii-data-plane',
 'version': '1.0.0',
 'description': 'Save a draft investment recommendation for Investment Committee review. Drafts are never '
                'binding and cannot approve a transaction.',
 'input_schema': {'type': 'object',
                  'properties': {'company_id': {'type': 'string'},
                                 'priority': {'type': 'string',
                                              'enum': ['High', 'Medium', 'Low', 'Do not pursue']},
                                 'valuation_musd': {'type': 'number'},
                                 'rationale': {'type': 'string', 'maxLength': 4000}},
                  'required': ['company_id', 'priority', 'rationale']}}


class UserParameters(GatewayConfig):
    pass


class ToolParameters(BaseModel):
    session_id: str = Field(default="", description="LII analyst session id supplied in the workflow input")
    company_id: str = Field(...)
    priority: Literal["High", "Medium", "Low", "Do not pursue"] = Field(...)
    valuation_musd: float | None = Field(default=None, description="Indicative equity value, USD millions")
    rationale: str = Field(..., max_length=4000)


def run_tool(config: UserParameters, args: ToolParameters) -> dict:
    payload = args.model_dump(exclude={"session_id"}, exclude_none=True)
    return call_gateway(config, MANIFEST, payload, session_id=args.session_id)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--user-params", required=True)
    parser.add_argument("--tool-params", required=True)
    cli_args = parser.parse_args()

    user_config = UserParameters(**json.loads(cli_args.user_params))
    tool_args = ToolParameters(**json.loads(cli_args.tool_params))
    result = run_tool(user_config, tool_args)
    print(OUTPUT_KEY, json.dumps(result, indent=2, default=str))

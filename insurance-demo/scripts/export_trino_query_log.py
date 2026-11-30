#!/usr/bin/env python3
"""
Export recent MediShield claim lookups from Trino's query history to JSON Lines.

Reads system.runtime.queries, which Trino keeps in memory only briefly
(by default about the last 100 finished queries, each for at least 15 minutes).
Run it right after the demo, or use your Ranger / Trino event-listener audit
in production. Non-admin users only see their own queries, so connect as the
same CDP user the agent's lookup tool uses.

Uses the same settings as agent/tools/lookup_claim_features:
  TRINO_HOST (or TRINO_JDBC_URL), TRINO_PORT=443, TRINO_HTTP_SCHEME=https
  TRINO_USER or HADOOP_USER_NAME, and WORKLOAD_PASSWORD (or TRINO_PASSWORD / TRINO_JWT)

  python scripts/export_trino_query_log.py --out audit/warehouse_queries.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.parse import urlparse

CLAIM_ID_RE = re.compile(r"CLM-\d{5}", re.IGNORECASE)

QUERY = """
SELECT query_id, "user", source, state, created, query
FROM system.runtime.queries
WHERE lower(query) LIKE '%claim_features%'
  AND lower(query) NOT LIKE '%system.runtime.queries%'
ORDER BY created
"""


def connect():
    import trino.dbapi
    from trino.auth import BasicAuthentication, JWTAuthentication

    host = os.getenv("TRINO_HOST", "").strip()
    port = int(os.getenv("TRINO_PORT", "443"))
    scheme = os.getenv("TRINO_HTTP_SCHEME", "https")
    jdbc = os.getenv("TRINO_JDBC_URL", "").strip()
    if jdbc:
        parsed = urlparse(jdbc.replace("jdbc:trino://", "trino://"))
        host = parsed.hostname or host
        port = parsed.port or port
    host = host.replace("https://", "").replace("http://", "").split("/")[0]
    if not host:
        raise SystemExit("Set TRINO_HOST or TRINO_JDBC_URL.")

    user = os.getenv("TRINO_USER", "").strip() or os.getenv("HADOOP_USER_NAME", "").strip() or "cdsw"
    jwt = os.getenv("TRINO_JWT", "").strip()
    password = os.getenv("WORKLOAD_PASSWORD", "") or os.getenv("TRINO_PASSWORD", "")
    if jwt:
        auth = JWTAuthentication(jwt)
    elif password:
        auth = BasicAuthentication(user, password)
    else:
        raise SystemExit("Set WORKLOAD_PASSWORD, TRINO_PASSWORD, or TRINO_JWT.")

    return trino.dbapi.connect(
        host=host,
        port=port,
        user=user,
        auth=auth,
        http_scheme=scheme,
        catalog="system",
        schema="runtime",
        source="medishield-audit-export",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="audit/warehouse_queries.jsonl")
    args = parser.parse_args()

    cur = connect().cursor()
    cur.execute(QUERY)
    rows = cur.fetchall()
    columns = [d[0] for d in cur.description]

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        for row in rows:
            record = dict(zip(columns, row))
            match = CLAIM_ID_RE.search(str(record.get("query") or ""))
            record["claim_id"] = match.group(0).upper() if match else None
            handle.write(json.dumps(record, default=str) + "\n")

    print(f"Wrote {len(rows)} claim_features queries to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

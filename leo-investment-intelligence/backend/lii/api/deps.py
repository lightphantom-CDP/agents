"""Request identity for the proof of concept.

Humans are identified by ``X-LII-User`` / ``X-LII-Role`` headers, which in CCF are expected to be set
by the authenticating ingress (OIDC) and stripped from client requests. Services authenticate with
bearer tokens: the IR controller and the telemetry/tool clients each have their own token.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request

from ..platform import Platform

HUMAN_ROLES = {"analyst", "deal_lead", "seller", "security_officer", "kyc_officer", "investment_committee", "admin"}


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str


def platform(request: Request) -> Platform:
    return request.app.state.platform


def principal(
    request: Request,
    x_lii_user: str = Header(default="anonymous"),
    x_lii_role: str = Header(default="analyst"),
    authorization: str | None = Header(default=None),
) -> Principal:
    settings = request.app.state.platform.settings
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if hmac.compare_digest(token, settings.controller_token):
            return Principal("ir-controller", "controller")
        if hmac.compare_digest(token, settings.telemetry_token):
            return Principal("telemetry-client", "telemetry")
        raise HTTPException(401, "invalid service token")
    if x_lii_role not in HUMAN_ROLES:
        raise HTTPException(403, f"unknown role {x_lii_role}")
    return Principal(x_lii_user, x_lii_role)


def require(*roles: str):
    def dep(p: Principal = Depends(principal)) -> Principal:
        if p.role not in roles and p.role != "admin":
            raise HTTPException(403, f"requires role in {sorted(roles)}")
        return p

    return dep

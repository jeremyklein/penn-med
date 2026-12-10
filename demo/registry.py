"""Identity, grants and the policy decision every model, tool and agent call goes through.

Stand-in for Penn's identity provider + gateway policy: short-lived signed tokens, an agent registry,
and a grant that is checked live on every call (so revocation does not wait for a token to expire).
"""

import secrets
import time

import jwt
from django.conf import settings

from .models import Agent, Grant, Patient

ALGORITHM = "HS256"
ISSUER = "pennmed-demo-idp"


class Refused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _sign(claims: dict, ttl: int | None = None) -> str:
    now = int(time.time())
    claims = {"iss": ISSUER, "iat": now, "exp": now + (ttl or settings.TOKEN_TTL_SECONDS), **claims}
    return jwt.encode(claims, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode(token: str, audience: str | None = None) -> dict:
    """Verify a token. A token minted for one API (it has an audience) is not accepted anywhere else."""
    if not token:
        raise Refused("no_token", "No credential presented")
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM], issuer=ISSUER, audience=audience)
    except jwt.PyJWTError as exc:
        raise Refused("invalid_token", f"Credential rejected: {exc}") from exc


def _registered_agent(name: str) -> Grant:
    agent = Agent.objects.filter(name=name, registered=True).first()
    if agent is None:
        raise Refused("unregistered_agent", f"Agent '{name}' is not in the registry")
    grant = Grant.objects.filter(agent=agent).first()
    if grant is None:
        raise Refused("no_grant", f"Agent '{name}' has no grant")
    if not grant.active:
        raise Refused("grant_revoked", f"Grant for '{name}' was revoked by {grant.revoked_by or 'an operator'}")
    return grant


def issue_user_token(patient: Patient) -> str:
    """What the portal sign-in yields: the person, and nothing else."""
    return _sign({"sub": f"patient:{patient.mrn}", "typ": "user", "name": patient.name})


def issue_obo_token(user_token: str, agent_name: str) -> str:
    """Token exchange: the agent acts on behalf of the signed-in person (sub = person, act = agent).

    No shared service account: every downstream call still carries the person as the subject.
    """
    user = decode(user_token)
    if user.get("typ") != "user":
        raise Refused("invalid_subject", "On-behalf-of exchange needs a user token")
    grant = _registered_agent(agent_name)
    return _sign(
        {"sub": user["sub"], "typ": "obo", "act": {"sub": f"agent:{agent_name}"}, "scope": grant.scopes}
    )


def exchange_token(subject_token: str, client_id: str, client_secret: str) -> dict:
    """RFC 8693 token exchange, as a gateway calls it (Anypoint's OAuth 2.0 on-behalf-of credential injection).

    The gateway presents the signed-in person's token plus the agent's own client credentials, and gets back
    a short-lived token whose subject is still the person and whose actor is the agent.
    """
    import hmac
    import os

    expected = os.environ.get("OBO_CLIENT_SECRET", "")
    if not expected or not hmac.compare_digest(client_secret or "", expected):
        raise Refused("invalid_client", "Token exchange client rejected")
    token = issue_obo_token(subject_token, client_id)
    return {"access_token": token, "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
            "token_type": "Bearer", "expires_in": settings.TOKEN_TTL_SECONDS}


def issue_agent_token(agent_name: str, ttl: int | None = None) -> str:
    """Client-credentials style token for an unattended agent: the agent is the subject."""
    grant = _registered_agent(agent_name)
    return _sign({"sub": f"agent:{agent_name}", "typ": "agent", "scope": grant.scopes}, ttl)


API_TOKEN_TTL_SECONDS = 120


def issue_workload_token(agent_name: str, ttl: int = 900) -> str:
    """The identity the platform attests when it starts an unattended agent. No API accepts it directly.

    Refused for an agent that is not in the registry or whose grant is revoked: no credential is issued.
    """
    _registered_agent(agent_name)
    return _sign({"sub": f"agent:{agent_name}", "typ": "workload"}, ttl)


def exchange_for_api(subject_token: str, audience: str, scope_prefix: str = "") -> dict:
    """RFC 8693 token exchange for an unattended agent: workload identity in, short-lived API token out.

    The token names one audience (one API) and carries only the scopes in the agent's grant. The agent never
    receives the system of record's own key; the gateway holds that.
    """
    claims = decode(subject_token)
    if claims.get("typ") != "workload":
        raise Refused("invalid_subject", "Token exchange needs the agent's workload identity")
    name = acting_agent(claims)
    grant = _registered_agent(name)
    scopes = [s for s in grant.scopes if s.startswith(scope_prefix)]
    token = _sign({"sub": f"agent:{name}", "typ": "api", "aud": audience, "scope": scopes, "jti": secrets.token_hex(8)},
                  API_TOKEN_TTL_SECONDS)
    return {"access_token": token, "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
            "token_type": "Bearer", "expires_in": API_TOKEN_TTL_SECONDS, "scope": " ".join(scopes)}


def acting_agent(claims: dict) -> str:
    actor = (claims.get("act") or {}).get("sub") or claims.get("sub", "")
    return actor.removeprefix("agent:") if actor.startswith("agent:") else ""


def actor_label(claims: dict) -> str:
    act = (claims.get("act") or {}).get("sub")
    return f"sub={claims.get('sub')} act={act}" if act else f"sub={claims.get('sub')}"


def authorize(token: str, scope: str, patient_mrn: str | None = None) -> dict:
    """Allow or refuse one call. Checks the registry and the grant as they are *now*."""
    claims = decode(token)
    agent_name = acting_agent(claims)
    if not agent_name:
        raise Refused("no_agent", "Call does not identify a registered agent")
    grant = _registered_agent(agent_name)
    if scope not in grant.scopes or scope not in claims.get("scope", []):
        raise Refused("out_of_grant", f"'{scope}' is outside the grant of '{agent_name}'")
    subject = claims.get("sub", "")
    if subject.startswith("patient:") and patient_mrn and subject != f"patient:{patient_mrn}":
        raise Refused("wrong_subject", "A person's delegation only reaches their own record")
    return claims

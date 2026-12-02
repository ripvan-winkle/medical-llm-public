"""Verification contract only; no trusted deployment adapter is registered."""

from dataclasses import dataclass
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Callable

_proof_key = secrets.token_bytes(32)
_max_instances = 256


@dataclass(frozen=True)
class DeploymentIdentity:
    generation: str
    artifact_digest: str
    database_identity: str
    instances: frozenset[str]


@dataclass(frozen=True)
class QuiescenceEvidence:
    deployment: DeploymentIdentity
    stopped_instances: frozenset[str]
    entry_closed: bool
    scheduling_disabled: bool
    inventory_complete: bool
    in_flight_results_unknown: bool
    issued_at: int
    expires_at: int


@dataclass(frozen=True)
class LegacyProof:
    expected: DeploymentIdentity
    evidence: QuiescenceEvidence
    signature: bytes


def _proof_payload(expected: DeploymentIdentity, evidence: QuiescenceEvidence) -> bytes:
    if not isinstance(expected, DeploymentIdentity) or not isinstance(evidence, QuiescenceEvidence):
        raise ValueError("invalid legacy proof")
    for value in (expected, evidence.deployment):
        if (not isinstance(value, DeploymentIdentity) or not isinstance(value.generation, str)
            or not 0 < len(value.generation) <= 128 or not isinstance(value.artifact_digest, str)
            or len(value.artifact_digest) != 71 or not isinstance(value.database_identity, str)
            or not 0 < len(value.database_identity) <= 256 or not isinstance(value.instances, frozenset)
            or not 0 < len(value.instances) <= _max_instances
            or any(not isinstance(item, str) or not 0 < len(item) <= 128 for item in value.instances)):
            raise ValueError("invalid legacy identity")
    if (not isinstance(evidence.stopped_instances, frozenset) or len(evidence.stopped_instances) > _max_instances
        or any(not isinstance(item, str) or not 0 < len(item) <= 128 for item in evidence.stopped_instances)):
        raise ValueError("invalid legacy inventory")
    if (any(type(value) is not bool for value in (evidence.entry_closed, evidence.scheduling_disabled,
            evidence.inventory_complete, evidence.in_flight_results_unknown))
        or any(type(value) is not int or not 0 <= value <= 2**63 - 1 for value in (evidence.issued_at, evidence.expires_at))):
        raise ValueError("invalid legacy evidence")
    def identity(value: DeploymentIdentity) -> dict:
        return {"generation": value.generation, "artifact_digest": value.artifact_digest,
                "database_identity": value.database_identity, "instances": sorted(value.instances)}
    return json.dumps({"expected": identity(expected), "deployment": identity(evidence.deployment),
                       "stopped_instances": sorted(evidence.stopped_instances), "entry_closed": evidence.entry_closed,
                       "scheduling_disabled": evidence.scheduling_disabled, "inventory_complete": evidence.inventory_complete,
                       "in_flight_results_unknown": evidence.in_flight_results_unknown,
                       "issued_at": evidence.issued_at, "expires_at": evidence.expires_at},
                      sort_keys=True, separators=(",", ":")).encode()


def prepare_legacy_proof(expected: DeploymentIdentity, evidence: QuiescenceEvidence,
                         verify_control_plane: Callable[[QuiescenceEvidence], bool]) -> LegacyProof:
    """Call the trusted control plane before opening the document transaction."""
    payload = _proof_payload(expected, evidence)
    if legacy_protection_required(expected, evidence, verify_control_plane, int(time.time())):
        raise ValueError("legacy proof unavailable")
    signature = hmac.digest(_proof_key, payload, hashlib.sha256)
    return LegacyProof(expected, evidence, signature)


def locally_valid_legacy_proof(proof: LegacyProof | None) -> bool:
    if not isinstance(proof, LegacyProof) or not isinstance(proof.signature, bytes):
        return False
    try:
        signature = hmac.digest(_proof_key, _proof_payload(proof.expected, proof.evidence), hashlib.sha256)
        return hmac.compare_digest(signature, proof.signature) and not legacy_protection_required(
            proof.expected, proof.evidence, lambda _: True, int(time.time()))
    except Exception:
        return False


def legacy_protection_required(expected: DeploymentIdentity | None = None,
                               evidence: QuiescenceEvidence | None = None,
                               verify_control_plane: Callable[[QuiescenceEvidence], bool] | None = None,
                               now: int | None = None) -> bool:
    if expected is None or evidence is None or verify_control_plane is None or type(now) is not int:
        return True
    if (not expected.generation or not re.fullmatch(r"sha256:[0-9a-f]{64}", expected.artifact_digest) or not expected.database_identity
        or not expected.instances or evidence.deployment != expected or evidence.stopped_instances != expected.instances
        or evidence.entry_closed is not True or evidence.scheduling_disabled is not True or evidence.inventory_complete is not True
        or type(evidence.in_flight_results_unknown) is not bool
        or type(evidence.issued_at) is not int or type(evidence.expires_at) is not int
        or not 0 <= evidence.issued_at <= now < evidence.expires_at):
        return True
    try:
        return verify_control_plane(evidence) is not True
    except Exception:
        return True


def legacy_document_blocked(active_record: bool, expected: DeploymentIdentity | None = None,
                            evidence: QuiescenceEvidence | None = None,
                            verify_control_plane: Callable[[QuiescenceEvidence], bool] | None = None,
                            now: int | None = None) -> bool:
    return active_record and legacy_protection_required(expected, evidence, verify_control_plane, now)

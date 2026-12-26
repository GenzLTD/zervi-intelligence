"""Contract-as-truth loader for zervi-intelligence (stdlib only, Python 3.14).

Implements a deliberate subset of JSON Schema 2020-12 keywords so the catalog can be
validated without third-party packages. The Rust gateway validates the SAME files with
an independent set of structural assertions (see rust/src/contract.rs).

Supported keywords: $ref (local #/$defs/...), type, const, enum, pattern, minLength,
minItems, minimum, maximum, required, properties, items, additionalProperties.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
RUN_DIR = Path(__import__("os").environ.get("ZI_RUN_DIR", str(ROOT / "run")))


def load_json(name: str) -> dict:
    with (CONTRACTS / name).open("r", encoding="utf-8") as f:
        return json.load(f)


def catalog() -> dict:
    return load_json("tool-catalog.json")


def schema() -> dict:
    return load_json("tool-catalog.schema.json")


def governance() -> dict:
    return load_json("governance.json")


def discover() -> dict:
    return load_json("discover.json")


def canonical_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def catalog_digest(cat: dict | None = None) -> str:
    return hashlib.sha256(canonical_bytes(cat or catalog())).hexdigest()


class SchemaValidator:
    def __init__(self, root_schema: dict):
        self.root = root_schema

    def validate(self, instance: Any, sch: dict | None = None, path: str = "$") -> list[str]:
        sch = self.root if sch is None else sch
        errors: list[str] = []
        if "$ref" in sch:
            ref = sch["$ref"]
            if not ref.startswith("#/$defs/"):
                errors.append(f"{path}: unsupported $ref {ref}")
                return errors
            target = self.root.get("$defs", {}).get(ref.split("/")[-1])
            if target is None:
                errors.append(f"{path}: unresolved $ref {ref}")
                return errors
            return self.validate(instance, target, path)
        t = sch.get("type")
        if t == "object" and not isinstance(instance, dict):
            errors.append(f"{path}: expected object")
            return errors
        if t == "array" and not isinstance(instance, list):
            errors.append(f"{path}: expected array")
            return errors
        if t == "string" and not isinstance(instance, str):
            errors.append(f"{path}: expected string")
            return errors
        if t == "integer" and (not isinstance(instance, int) or isinstance(instance, bool)):
            errors.append(f"{path}: expected integer")
            return errors
        if t == "boolean" and not isinstance(instance, bool):
            errors.append(f"{path}: expected boolean")
            return errors
        if "const" in sch and instance != sch["const"]:
            errors.append(f"{path}: expected const {sch['const']!r}")
        if "enum" in sch and instance not in sch["enum"]:
            errors.append(f"{path}: not in enum {sch['enum']!r}")
        if isinstance(instance, str):
            if "pattern" in sch and not re.search(sch["pattern"], instance):
                errors.append(f"{path}: does not match pattern {sch['pattern']}")
            if "minLength" in sch and len(instance) < sch["minLength"]:
                errors.append(f"{path}: shorter than minLength")
        if isinstance(instance, int) and not isinstance(instance, bool):
            if "minimum" in sch and instance < sch["minimum"]:
                errors.append(f"{path}: below minimum")
            if "maximum" in sch and instance > sch["maximum"]:
                errors.append(f"{path}: above maximum")
        if isinstance(instance, list):
            if "minItems" in sch and len(instance) < sch["minItems"]:
                errors.append(f"{path}: fewer than minItems")
            if "items" in sch:
                for i, item in enumerate(instance):
                    errors += self.validate(item, sch["items"], f"{path}[{i}]")
        if isinstance(instance, dict):
            for key in sch.get("required", []):
                if key not in instance:
                    errors.append(f"{path}: missing required {key}")
            props = sch.get("properties", {})
            for key, value in instance.items():
                if key in props:
                    errors += self.validate(value, props[key], f"{path}.{key}")
                elif sch.get("additionalProperties") is False:
                    errors.append(f"{path}: additional property {key} not allowed")
        return errors


def semantic_errors(cat: dict, gov: dict | None = None) -> list[str]:
    """Cross-file invariants: catalog <-> governance <-> discover consistency."""
    gov = gov or governance()
    errors: list[str] = []
    names = [t["name"] for t in cat["tools"]]
    if len(names) != len(set(names)):
        errors.append("duplicate tool names")
    tiers = gov["riskTiers"]
    for t in cat["tools"]:
        n, tier = t["name"], t["riskTier"]
        if t["mcpName"] != n:
            errors.append(f"{n}: mcpName != name (gateway routes on Mcp-Name)")
        if tier not in tiers:
            errors.append(f"{n}: unknown riskTier {tier}")
            continue
        spec = tiers[tier]
        if spec.get("requiresIdempotencyKey") and not t["requiresIdempotencyKey"]:
            errors.append(f"{n}: {tier} requires idempotency key")
        if t["requiresApproval"] != (spec["approval"] != "none"):
            if tier != "R4":
                errors.append(f"{n}: requiresApproval disagrees with {tier} approval policy")
        mode = t.get("approvalMode")
        expected = {"R0": "none", "R1": "none", "R2": "single", "R3": "dual", "R4": "dual"}[tier]
        if mode != expected:
            errors.append(f"{n}: approvalMode {mode} != {expected} for {tier}")
        if tier == "R4" and spec["approval"] != "denied":
            errors.append(f"{n}: R4 must be denied")
        ischema = t["inputSchema"]
        for key in ischema.get("required", []):
            if key not in ischema.get("properties", {}):
                errors.append(f"{n}: required input {key} missing from properties")
    disc_tools = set(discover()["servers"][0]["tools"])
    if disc_tools != set(names):
        errors.append("discover.json tool list != tool-catalog.json")
    return errors


def validate_all() -> list[str]:
    cat, sch = catalog(), schema()
    errs = SchemaValidator(sch).validate(cat)
    errs += [f"semantic: {e}" for e in semantic_errors(cat)]
    return errs


def get_tool(name: str, cat: dict | None = None) -> dict | None:
    for t in (cat or catalog())["tools"]:
        if t["name"] == name:
            return t
    return None

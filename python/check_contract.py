#!/usr/bin/env python3
"""Validate the contract truth source and emit contracts/tool-catalog.digest.json."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zi_contract import CONTRACTS, catalog, catalog_digest, governance, validate_all  # noqa: E402


def main() -> int:
    errs = validate_all()
    if errs:
        print("FAIL contract validation:")
        for e in errs:
            print("  -", e)
        return 1
    cat, gov = catalog(), governance()
    digest = {
        "sha256": catalog_digest(cat),
        "catalogVersion": cat["catalogVersion"],
        "protocolVersion": cat["protocolVersion"],
        "toolCount": len(cat["tools"]),
        "tools": [t["name"] for t in cat["tools"]],
        "riskTiers": sorted({t["riskTier"] for t in cat["tools"]}),
        "idempotentTools": [t["name"] for t in cat["tools"] if t["requiresIdempotencyKey"]],
        "requestStateSecretEnv": gov["requestState"]["secretEnv"],
    }
    (CONTRACTS / "tool-catalog.digest.json").write_text(
        json.dumps(digest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("OK contract validated")
    print(f"   digest={digest['sha256']}")
    print(f"   tools={digest['toolCount']} tiers={','.join(digest['riskTiers'])}")
    print(f"   idempotent={','.join(digest['idempotentTools'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

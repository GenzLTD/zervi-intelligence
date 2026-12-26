//! Independent Rust-side validation of the SAME contract files the Python layer reads.
//! This is deliberately NOT a JSON Schema engine: different implementation => real
//! cross-language consistency check rather than one library validating itself twice.
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::path::{Path, PathBuf};

pub fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf()
}

pub fn contracts_dir() -> PathBuf {
    repo_root().join("contracts")
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Contract {
    #[serde(rename = "$schema")]
    pub schema_ref: Option<String>,
    #[serde(rename = "protocolVersion")]
    pub protocol_version: String,
    #[serde(rename = "catalogVersion")]
    pub catalog_version: String,
    pub server: Server,
    #[serde(rename = "cachePolicy")]
    pub cache_policy: CachePolicy,
    pub tools: Vec<Tool>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Server {
    pub name: String,
    pub description: Option<String>,
    #[serde(rename = "mcpPath")]
    pub mcp_path: String,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct CachePolicy {
    #[serde(rename = "listMethod")]
    pub list_method: String,
    #[serde(rename = "ttlMs")]
    pub ttl_ms: u64,
    #[serde(rename = "cacheScope")]
    pub cache_scope: String,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Tool {
    pub name: String,
    #[serde(rename = "mcpMethod")]
    pub mcp_method: String,
    #[serde(rename = "mcpName")]
    pub mcp_name: String,
    pub description: String,
    #[serde(rename = "riskTier")]
    pub risk_tier: String,
    #[serde(rename = "sideEffects")]
    pub side_effects: String,
    #[serde(rename = "requiresApproval")]
    pub requires_approval: bool,
    #[serde(rename = "approvalMode")]
    pub approval_mode: Option<String>,
    #[serde(rename = "requiresIdempotencyKey")]
    pub requires_idempotency_key: bool,
    #[serde(rename = "inputSchema")]
    pub input_schema: Value,
    #[serde(rename = "outputSchema")]
    pub output_schema: Value,
    pub implementation: Implementation,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Implementation {
    pub layer: String,
    pub handler: String,
}

impl Contract {
    pub fn load() -> Result<Self, String> {
        let text = std::fs::read_to_string(contracts_dir().join("tool-catalog.json"))
            .map_err(|e| format!("read tool-catalog.json: {e}"))?;
        serde_json::from_str(&text).map_err(|e| format!("parse tool-catalog.json: {e}"))
    }

    pub fn tool(&self, name: &str) -> Option<&Tool> {
        self.tools.iter().find(|t| t.name == name)
    }

    /// Canonical byte form must match python/zi_contract.py canonical_bytes():
    /// sorted keys, no whitespace, UTF-8 (serde_json Map is BTreeMap by default).
    pub fn canonical_bytes(&self) -> Vec<u8> {
        let value: Value = serde_json::from_str(
            &std::fs::read_to_string(contracts_dir().join("tool-catalog.json")).unwrap(),
        )
        .unwrap();
        serde_json::to_vec(&value).unwrap()
    }

    pub fn sha256(&self) -> String {
        let mut h = Sha256::new();
        h.update(self.canonical_bytes());
        hex::encode(h.finalize())
    }

    /// Structural + cross-file assertions independent from the Python validator.
    pub fn validate(&self) -> Result<(), Vec<String>> {
        let mut e = Vec::new();
        if self.protocol_version != "2026-07-28" {
            e.push(format!("protocolVersion must be 2026-07-28, got {}", self.protocol_version));
        }
        if !self.server.mcp_path.starts_with('/') {
            e.push("server.mcpPath must be absolute".into());
        }
        if self.cache_policy.list_method != "tools/list" || self.cache_policy.ttl_ms == 0 {
            e.push("cachePolicy must expose a cacheable tools/list".into());
        }
        let mut names = HashSet::new();
        for t in &self.tools {
            if !names.insert(t.name.as_str()) {
                e.push(format!("duplicate tool {}", t.name));
            }
            if t.mcp_name != t.name || t.mcp_method != "tools/call" {
                e.push(format!("{}: mcpMethod/mcpName do not match routing headers", t.name));
            }
            if t.input_schema.get("type").and_then(Value::as_str) != Some("object") {
                e.push(format!("{}: inputSchema.type must be object", t.name));
            }
            if t.output_schema.get("type").and_then(Value::as_str) != Some("object") {
                e.push(format!("{}: outputSchema.type must be object", t.name));
            }
            let expected_mode = match t.risk_tier.as_str() {
                "R0" | "R1" => "none",
                "R2" => "single",
                "R3" | "R4" => "dual",
                other => { e.push(format!("{}: unknown tier {other}", t.name)); "none" }
            };
            if t.approval_mode.as_deref().unwrap_or("none") != expected_mode {
                e.push(format!("{}: approvalMode mismatch for {}", t.name, t.risk_tier));
            }
            if matches!(t.risk_tier.as_str(), "R3" | "R4") && !t.requires_idempotency_key {
                e.push(format!("{}: {} requires idempotency key", t.name, t.risk_tier));
            }
            if matches!(t.risk_tier.as_str(), "R2" | "R3" | "R4") && !t.requires_approval {
                e.push(format!("{}: {} requires approval", t.name, t.risk_tier));
            }
            if !matches!(t.implementation.layer.as_str(), "python" | "rust" | "java-readonly") {
                e.push(format!("{}: unknown layer {}", t.name, t.implementation.layer));
            }
        }
        // Cross-file: governance.json and discover.json must agree with the catalog.
        let gov: Value = serde_json::from_str(
            &std::fs::read_to_string(contracts_dir().join("governance.json")).unwrap_or_default(),
        )
        .unwrap_or(Value::Null);
        if gov["stateless"]["forbiddenHeaders"]
            .as_array()
            .map(|a| a.iter().any(|v| v.as_str() == Some("Mcp-Session-Id")))
            != Some(true)
        {
            e.push("governance: Mcp-Session-Id must be forbidden (stateless core)".into());
        }
        if gov["requestState"]["minSecretBytes"].as_u64().unwrap_or(0) < 32 {
            e.push("governance: requestState secret must be >= 32 bytes".into());
        }
        if gov["riskTiers"]["R4"]["approval"].as_str() != Some("denied") {
            e.push("governance: R4 must be denied".into());
        }
        let disc: Value = serde_json::from_str(
            &std::fs::read_to_string(contracts_dir().join("discover.json")).unwrap_or_default(),
        )
        .unwrap_or(Value::Null);
        let empty: Vec<Value> = Vec::new();
        let disc_tools: HashSet<&str> = disc["servers"][0]["tools"]
            .as_array()
            .unwrap_or(&empty)
            .iter()
            .filter_map(|v| v.as_str())
            .collect();
        if disc_tools != names {
            e.push("discover.json tool list != tool-catalog.json".into());
        }
        // Digest file (emitted by python/check_contract.py) must match Rust's own hash.
        let digest_file = contracts_dir().join("tool-catalog.digest.json");
        if let Ok(txt) = std::fs::read_to_string(&digest_file) {
            let d: Value = serde_json::from_str(&txt).unwrap_or(Value::Null);
            if d["sha256"].as_str() != Some(self.sha256().as_str()) {
                e.push(format!("digest mismatch: python={:?} rust={}", d["sha256"], self.sha256()));
            }
        } else {
            e.push("tool-catalog.digest.json missing (run python/check_contract.py first)".into());
        }
        if e.is_empty() { Ok(()) } else { Err(e) }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn loads_and_validates_same_contract() {
        let c = Contract::load().expect("load");
        c.validate().unwrap_or_else(|e| panic!("contract errors: {e:#?}"));
        assert_eq!(c.tools.len(), 5);
    }

    #[test]
    fn digest_is_stable_and_matches_python() {
        let c = Contract::load().unwrap();
        let d: Value = serde_json::from_str(
            &std::fs::read_to_string(contracts_dir().join("tool-catalog.digest.json")).unwrap(),
        )
        .unwrap();
        assert_eq!(c.sha256(), d["sha256"].as_str().unwrap(), "canonical bytes differ across languages");
        assert_eq!(c.sha256().len(), 64);
    }

    #[test]
    fn whitelist_lookup_is_contract_driven() {
        let c = Contract::load().unwrap();
        assert!(c.tool("rag.query").is_some());
        assert!(c.tool("not.in.catalog").is_none());
        assert_eq!(c.tool("voucher.post").unwrap().risk_tier, "R3");
    }

    #[test]
    fn contract_path_is_repo_relative() {
        assert!(contracts_dir().join("governance.json").exists());
        assert!(Path::new(&repo_root()).join("python/server.py").exists());
    }
}

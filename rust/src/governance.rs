//! Governance primitives for the Rust data plane. Must be byte-compatible with
//! python/zi_governance.py (the MRTR requestState issued by Python is verified here).
use axum::http::HeaderMap;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use chrono::Utc;
use hmac::{Hmac, Mac};
use serde_json::{json, Value};
use sha2::Sha256;
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use crate::contract::repo_root;

type HmacSha256 = Hmac<Sha256>;
pub const SECRET_ENV: &str = "ZI_REQUEST_STATE_SECRET";

pub fn secret() -> Result<Vec<u8>, String> {
    let b = std::env::var(SECRET_ENV).unwrap_or_default().into_bytes();
    if b.len() < 32 {
        Err(format!("{SECRET_ENV} missing or shorter than 32 bytes"))
    } else {
        Ok(b)
    }
}

/// base64url(json_payload) + "." + hex(HMAC-SHA256(secret, base64url_payload))
pub fn sign_state(payload: &Value, key: &[u8]) -> String {
    let blob = URL_SAFE_NO_PAD.encode(serde_json::to_vec(payload).unwrap());
    let mut mac = HmacSha256::new_from_slice(key).unwrap();
    mac.update(blob.as_bytes());
    format!("{}.{}", blob, hex::encode(mac.finalize().into_bytes()))
}

pub fn verify_state(token: &str, key: &[u8]) -> Result<Value, String> {
    let parts: Vec<&str> = token.split('.').collect();
    if parts.len() != 2 {
        return Err("malformed requestState".into());
    }
    let mut mac = HmacSha256::new_from_slice(key).unwrap();
    mac.update(parts[0].as_bytes());
    let expected = hex::encode(mac.finalize().into_bytes());
    if !constant_time_eq(expected.as_bytes(), parts[1].as_bytes()) {
        return Err("requestState HMAC verification failed (tampered or wrong secret)".into());
    }
    let raw = URL_SAFE_NO_PAD.decode(parts[0]).map_err(|e| e.to_string())?;
    serde_json::from_slice(&raw).map_err(|e| e.to_string())
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0u8;
    for (x, y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

pub fn trace_id(headers: &HeaderMap) -> String {
    let tp = headers
        .get("traceparent")
        .and_then(|v| v.to_str().ok())
        .unwrap_or("");
    let parts: Vec<&str> = tp.split('-').collect();
    if parts.len() == 4 && parts[0] == "00" && parts[1].len() == 32 && parts[1].chars().all(|c| c.is_ascii_hexdigit()) {
        parts[1].to_string()
    } else {
        "no-trace".to_string()
    }
}

pub fn run_dir() -> PathBuf {
    std::env::var("ZI_RUN_DIR").map(PathBuf::from).unwrap_or_else(|_| repo_root().join("run"))
}

pub fn audit(layer: &str, trace: &str, tool: &str, tier: &str, decision: &str, actor: &str, extra: Value) {
    static LOCK: Mutex<()> = Mutex::new(());
    let _guard = LOCK.lock().unwrap();
    let dir = run_dir();
    let _ = std::fs::create_dir_all(&dir);
    let mut rec = json!({
        "ts": Utc::now().format("%Y-%m-%dT%H:%M:%SZ").to_string(),
        "traceId": trace,
        "tool": tool,
        "riskTier": tier,
        "decision": decision,
        "actor": actor,
        "layer": layer,
    });
    if let (Some(obj), Value::Object(extra)) = (rec.as_object_mut(), extra) {
        for (k, v) in extra {
            obj.insert(k, v);
        }
    }
    use std::io::Write;
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(dir.join(format!("audit-{layer}.jsonl"))) {
        let _ = writeln!(f, "{}", serde_json::to_string(&rec).unwrap());
    }
}

pub fn rpc_error(rid: Value, code: i64, message: &str) -> Vec<u8> {
    serde_json::to_vec(&json!({"jsonrpc":"2.0","id":rid,"error":{"code":code,"message":message}})).unwrap()
}

#[derive(Clone, Default)]
pub struct IdempotencyStore {
    inner: Arc<Mutex<HashMap<String, Vec<u8>>>>,
}

impl IdempotencyStore {
    fn scope(tool: &str, key: &str) -> String {
        format!("{tool}:{key}")
    }
    pub fn get(&self, tool: &str, key: &str) -> Option<Vec<u8>> {
        self.inner.lock().unwrap().get(&Self::scope(tool, key)).cloned()
    }
    pub fn put(&self, tool: &str, key: &str, body: Vec<u8>) {
        self.inner.lock().unwrap().insert(Self::scope(tool, key), body);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hmac_roundtrip() {
        let key = b"zi-verify-secret-0123456789abcdefghijklmnopqrstuvwxyz";
        let payload = json!({"tool":"voucher.propose","rid":7});
        let tok = sign_state(&payload, key);
        assert_eq!(verify_state(&tok, key).unwrap(), payload);
        assert!(verify_state(&format!("{tok}x"), key).is_err());
    }

    #[test]
    fn trace_id_parses_w3c() {
        let mut h = HeaderMap::new();
        h.insert("traceparent", "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01".parse().unwrap());
        assert_eq!(trace_id(&h), "4bf92f3577b34da6a3ce929d0e0e4736");
    }

    #[test]
    fn idempotency_scope_is_tool_plus_key() {
        let s = IdempotencyStore::default();
        s.put("voucher.post", "k1", b"cached".to_vec());
        assert_eq!(s.get("voucher.post", "k1"), Some(b"cached".to_vec()));
        assert_eq!(s.get("other.tool", "k1"), None);
    }
}

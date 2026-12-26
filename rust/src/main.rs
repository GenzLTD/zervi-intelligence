//! zervi-intelligence Rust MCP gateway / data plane (M0 minimal slice).
//!
//! Contract-driven whitelist routing on Mcp-Method/Mcp-Name headers, stateless
//! MCP 2026-07-28 checks, gateway-side idempotency, cross-language requestState
//! HMAC verification, W3C trace propagation and JSONL audit.
#![allow(dead_code)] // contract structs mirror the full catalog even when a field is not yet routed on

mod contract;
mod governance;

use axum::body::{Body, Bytes};
use axum::extract::State;
use axum::http::{HeaderMap, StatusCode};
use axum::response::{IntoResponse, Json, Response};
use axum::routing::{get, post};
use axum::Router;
use serde_json::{json, Value};
use std::net::SocketAddr;
use std::sync::Arc;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpStream;

use contract::Contract;
use governance::{audit, rpc_error, secret, trace_id, verify_state, IdempotencyStore};

#[derive(Clone)]
struct AppState {
    contract: Arc<Contract>,
    secret: Vec<u8>,
    store: IdempotencyStore,
    upstream: SocketAddr,
}

const ALLOWED_FORWARD_HEADERS: &[&str] = &[
    "mcp-method", "mcp-name", "mcp-protocol-version", "traceparent", "tracestate", "baggage",
];

struct RawResp {
    status: u16,
    headers: Vec<(String, String)>,
    body: Vec<u8>,
}

#[tokio::main]
async fn main() {
    let contract = Contract::load().unwrap_or_else(|e| panic!("contract load: {e}"));
    if let Err(errs) = contract.validate() {
        eprintln!("contract validation FAILED:");
        for e in errs {
            eprintln!("  - {e}");
        }
        std::process::exit(2);
    }
    let key = secret().unwrap_or_else(|e| panic!("{e}"));
    let port: u16 = std::env::var("ZI_GW_PORT").unwrap_or_else(|_| "18700".into()).parse().unwrap();
    let upstream_port: u16 = std::env::var("ZI_PY_PORT").unwrap_or_else(|_| "18701".into()).parse().unwrap();
    let state = Arc::new(AppState {
        secret: key,
        store: IdempotencyStore::default(),
        upstream: SocketAddr::from(([127, 0, 0, 1], upstream_port)),
        contract: Arc::new(contract),
    });
    let app = Router::new()
        .route("/mcp", post(mcp))
        .route("/health", get(health))
        .route("/contracts/digest", get(digest_endpoint))
        .with_state(state.clone());
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", port)).await.unwrap();
    println!("[zi] gateway on http://127.0.0.1:{port}/mcp  digest={}  upstream=127.0.0.1:{upstream_port}",
             state.contract.sha256().chars().take(16).collect::<String>());
    use std::io::Write;
    let _ = std::io::stdout().flush();
    axum::serve(listener, app).await.unwrap();
}

async fn health(State(st): State<Arc<AppState>>) -> impl IntoResponse {
    Json(json!({"status":"ok","layer":"gateway","protocolVersion":"2026-07-28",
                "digest":st.contract.sha256(),"toolCount":st.contract.tools.len()}))
}

async fn digest_endpoint(State(st): State<Arc<AppState>>) -> impl IntoResponse {
    Json(json!({"digest":st.contract.sha256(),"layer":"gateway",
                "toolCount":st.contract.tools.len(),
                "tools":st.contract.tools.iter().map(|t|t.name.clone()).collect::<Vec<_>>()}))
}

fn deny(trace: &str, tool: &str, tier: &str, decision: &str,
        rid: Value, code: i64, msg: &str, status: u16) -> Response {
    audit("gateway", trace, tool, tier, decision, "gateway", json!({"code":code}));
    let mut b = Response::builder()
        .status(StatusCode::from_u16(status).unwrap())
        .header("Content-Type", "application/json")
        .header("X-ZI-Layer", "gateway")
        .header("X-ZI-Chain", "gateway");
    b.body(Body::from(rpc_error(rid, code, msg))).unwrap()
}

fn to_response(raw: RawResp, chain: &str, extra: &[(&str, &str)]) -> Response {
    let mut b = Response::builder().status(StatusCode::from_u16(raw.status).unwrap_or(StatusCode::OK));
    for (k, v) in &raw.headers {
        if matches!(k.as_str(), "content-length" | "connection" | "transfer-encoding" | "host") {
            continue;
        }
        b = b.header(k.as_str(), v.as_str());
    }
    for (k, v) in extra {
        b = b.header(*k, *v);
    }
    b = b.header("X-ZI-Chain", chain);
    b.body(Body::from(raw.body)).unwrap()
}

async fn forward(st: &AppState, headers: &HeaderMap, body: &[u8]) -> Result<RawResp, String> {
    let mut stream = TcpStream::connect(st.upstream).await.map_err(|e| e.to_string())?;
    let mut req = format!(
        "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n",
        st.upstream.port(), body.len()
    );
    for (k, v) in headers.iter() {
        if ALLOWED_FORWARD_HEADERS.contains(&k.as_str()) {
            if let Ok(s) = v.to_str() {
                req.push_str(&format!("{}: {}\r\n", k.as_str(), s));
            }
        }
    }
    req.push_str("\r\n");
    stream.write_all(req.as_bytes()).await.map_err(|e| e.to_string())?;
    stream.write_all(body).await.map_err(|e| e.to_string())?;
    let mut buf = Vec::new();
    stream.read_to_end(&mut buf).await.map_err(|e| e.to_string())?;
    let sep = buf.windows(4).position(|w| w == b"\r\n\r\n").ok_or("malformed upstream response")?;
    let head = String::from_utf8_lossy(&buf[..sep]);
    let mut lines = head.split("\r\n");
    let status = lines.next().and_then(|l| l.split_whitespace().nth(1)).and_then(|s| s.parse().ok()).unwrap_or(502);
    let hs: Vec<(String, String)> = lines
        .filter_map(|l| l.split_once(':'))
        .map(|(k, v)| (k.trim().to_lowercase(), v.trim().to_string()))
        .collect();
    Ok(RawResp { status, headers: hs, body: buf[sep + 4..].to_vec() })
}

async fn mcp(State(st): State<Arc<AppState>>, headers: HeaderMap, body: Bytes) -> Response {
    let trace = trace_id(&headers);
    let v: Value = match serde_json::from_slice(&body) {
        Ok(v) => v,
        Err(e) => return deny(&trace, "-", "-", "parse-error", Value::Null, -32700, &format!("parse error: {e}"), 400),
    };
    let rid = v.get("id").cloned().unwrap_or(Value::Null);
    let method = v.get("method").and_then(Value::as_str).unwrap_or("");
    let params = v.get("params").cloned().unwrap_or_else(|| json!({}));

    // ---- stateless core ----------------------------------------------------
    if headers.contains_key("mcp-session-id") {
        return deny(&trace, "-", "-", "stateless-denied", rid, -32000,
                    "stateless protocol: Mcp-Session-Id header is forbidden", 403);
    }
    if method == "initialize" || method == "notifications/initialized" {
        return deny(&trace, "-", "-", "stateless-denied", rid, -32001,
                    "stateless protocol: initialize handshake removed", 403);
    }
    if let Some(pv) = headers.get("mcp-protocol-version") {
        if pv.as_bytes() != b"2026-07-28" {
            return deny(&trace, "-", "-", "version-denied", rid, -32002,
                        "unsupported MCP-Protocol-Version", 403);
        }
    }
    let mcp_method = match headers.get("mcp-method").and_then(|x| x.to_str().ok()) {
        Some(s) => s.to_string(),
        None => return deny(&trace, "-", "-", "missing-header", rid, -32003,
                            "missing Mcp-Method header (required for gateway routing)", 403),
    };
    if mcp_method != method {
        return deny(&trace, "-", "-", "header-drift", rid, -32004,
                    "Mcp-Method header != JSON-RPC method", 403);
    }
    if method == "tools/list" || method == "server/discover" {
        audit("gateway", &trace, method, "-", "passthrough", "gateway", json!({}));
        let raw = match forward(&st, &headers, &serde_json::to_vec(&v).unwrap()).await {
            Ok(r) => r,
            Err(e) => return deny(&trace, method, "-", "upstream-error", rid, -32040, &e, 502),
        };
        return to_response(raw, "gateway,orchestration", &[]);
    }
    if method != "tools/call" {
        return deny(&trace, "-", "-", "method-not-found", rid, -32601,
                    &format!("method not found: {method}"), 403);
    }

    // ---- contract-driven whitelist -----------------------------------------
    let name = params.get("name").and_then(Value::as_str).unwrap_or("");
    let hdr_name = headers.get("mcp-name").and_then(|x| x.to_str().ok()).unwrap_or("");
    if hdr_name != name {
        return deny(&trace, name, "-", "header-drift", rid, -32005,
                    "Mcp-Name header != params.name", 403);
    }
    let tool = match st.contract.tool(name) {
        Some(t) => t.clone(),
        None => return deny(&trace, name, "-", "whitelist-denied", rid, -32030,
                            &format!("tool not in contract whitelist: {name}"), 403),
    };
    if tool.mcp_method != "tools/call" || tool.mcp_name != name {
        return deny(&trace, name, &tool.risk_tier, "whitelist-denied", rid, -32030,
                    "catalog mcpMethod/mcpName do not match routing headers", 403);
    }
    let tier = tool.risk_tier.as_str();
    if tier == "R4" {
        return deny(&trace, name, tier, "denied:r4", rid, -32020,
                    "R4 tools are never exposed to agents", 403);
    }
    let idem = params.get("arguments")
        .and_then(|a| a.get("idempotencyKey"))
        .and_then(Value::as_str)
        .or_else(|| params.get("idempotencyKey").and_then(Value::as_str))
        .map(str::to_string);
    if tool.requires_idempotency_key && idem.is_none() {
        return deny(&trace, name, tier, "missing-idempotency", rid, -32021,
                    "R3 tool requires idempotencyKey", 403);
    }
    if let Some(k) = &idem {
        if let Some(cached) = st.store.get(name, k) {
            audit("gateway", &trace, name, tier, "idempotent-replay", "gateway",
                  json!({"idempotencyKey":k}));
            return to_response(RawResp { status: 200, headers: vec![("content-type".into(), "application/json".into())], body: cached },
                               "gateway(cached)", &[("X-ZI-Idempotent-Replay", "gateway")]);
        }
    }
    // ---- cross-language requestState HMAC (Python signs, Rust verifies) -----
    if let Some(tok) = params.get("requestState").and_then(Value::as_str) {
        if let Err(e) = verify_state(tok, &st.secret) {
            return deny(&trace, name, tier, "hmac-denied", rid, -32012, &e, 403);
        }
        audit("gateway", &trace, name, tier, "hmac-verified", "gateway", json!({}));
    }

    // ---- propagate W3C trace context into _meta, then forward --------------
    let mut out = v.clone();
    if let Some(tp) = headers.get("traceparent").and_then(|x| x.to_str().ok()) {
        if out.get("params").and_then(|p| p.get("_meta")).is_none() {
            out["params"]["_meta"] = json!({});
        }
        out["params"]["_meta"]["traceparent"] = json!(tp);
    }
    let fwd = serde_json::to_vec(&out).unwrap();
    let raw = match forward(&st, &headers, &fwd).await {
        Ok(r) => r,
        Err(e) => return deny(&trace, name, tier, "upstream-error", rid, -32040, &e, 502),
    };
    audit("gateway", &trace, name, tier, "forwarded", "gateway",
          json!({"idempotencyKey":idem, "status":raw.status}));
    // Cache only completed executions, never an input_required round-trip.
    let is_mrtr = raw.headers.iter().any(|(k, v)| k == "x-zi-mrtr" && v == "input_required");
    let ok = raw.status == 200 && serde_json::from_slice::<Value>(&raw.body)
        .map(|r| r.get("result").is_some()).unwrap_or(false);
    if !is_mrtr && ok {
        if let Some(k) = &idem {
            st.store.put(name, k, raw.body.clone());
        }
    }
    to_response(raw, "gateway,orchestration", &[])
}

//! Opt-in crash reports sent to Sentry when the user clicks Send on the
//! recovery card. Only releases signed by the configured team include a DSN.

use std::time::Duration;

use gpui::{App, AsyncApp};
use serde_json::{json, Map, Value};

use crate::crash::{DebugImage, NativeFrame, Summary};

const DSN: Option<&str> = option_env!("STANENE_SENTRY_DSN");
const SEND_TIMEOUT: Duration = Duration::from_secs(10);

#[derive(Debug, PartialEq, Eq)]
struct Dsn {
    raw: String,
    public_key: String,
    envelope_url: String,
}

impl Dsn {
    fn parse(raw: &str) -> Option<Self> {
        let raw = raw.trim();
        let rest = raw.strip_prefix("https://")?;
        if rest.chars().any(char::is_whitespace) || rest.contains(['?', '#']) {
            return None;
        }
        let (auth, host_and_path) = rest.split_once('@')?;
        if auth.is_empty()
            || auth.contains(':')
            || !auth.bytes().all(|byte| byte.is_ascii_alphanumeric())
        {
            return None;
        }
        let (host, path) = host_and_path.split_once('/')?;
        if host.is_empty() || host.contains('@') {
            return None;
        }
        let trimmed = path.trim_matches('/');
        let (prefix, project_id) = match trimmed.rsplit_once('/') {
            Some((prefix, id)) => (format!("/{prefix}"), id),
            None => (String::new(), trimmed),
        };
        if project_id.is_empty() || !project_id.bytes().all(|byte| byte.is_ascii_digit()) {
            return None;
        }
        Some(Self {
            raw: raw.to_string(),
            public_key: auth.to_string(),
            envelope_url: format!("https://{host}{prefix}/api/{project_id}/envelope/"),
        })
    }

    fn auth_header(&self) -> String {
        format!(
            "Sentry sentry_version=7, sentry_client=stanene/{}, sentry_key={}",
            env!("CARGO_PKG_VERSION"),
            self.public_key
        )
    }
}

fn configured_dsn() -> Option<Dsn> {
    DSN.and_then(Dsn::parse)
}

/// Whether this build has a Sentry DSN and external telemetry opt-outs are off.
pub fn available() -> bool {
    configured_dsn().is_some() && !crate::telemetry::turned_off_outside()
}

/// Sends a crash summary the user chose to share. Calls `done` with delivery
/// success on the main thread.
pub fn send_crash_report(
    summary: Summary,
    cx: &mut App,
    done: impl FnOnce(bool, &mut App) + 'static,
) {
    let Some(dsn) = configured_dsn().filter(|_| !crate::telemetry::turned_off_outside()) else {
        done(false, cx);
        return;
    };
    let task = cx
        .background_executor()
        .spawn(async move { send(&dsn, &summary, crate::session::unix_now()) });
    cx.spawn(async move |cx: &mut AsyncApp| {
        let sent = match task.await {
            Ok(()) => true,
            Err(error) => {
                log::warn!("could not send crash report to Sentry: {error}");
                false
            }
        };
        cx.update(|cx| done(sent, cx));
    })
    .detach();
}

fn event_id() -> String {
    let id = crate::telemetry::random_id();
    if id.len() == 32 && id.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        id
    } else {
        "00000000000000000000000000000000".into()
    }
}

fn rfc3339_utc(unix: u64) -> String {
    let (year, month, day) = crate::crash::civil_date((unix / 86_400) as i64);
    let secs = unix % 86_400;
    format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z",
        secs / 3600,
        secs / 60 % 60,
        secs % 60
    )
}

fn native_frame_json(frame: &NativeFrame) -> Value {
    let mut map = Map::new();
    map.insert("package".into(), frame.image.clone().into());
    map.insert(
        "in_app".into(),
        frame.image.starts_with("stanene-browser").into(),
    );
    if frame.base > 0 {
        map.insert(
            "instruction_addr".into(),
            format!("0x{:x}", frame.base.saturating_add(frame.offset)).into(),
        );
        map.insert("image_addr".into(), format!("0x{:x}", frame.base).into());
    }
    if let Some(symbol) = &frame.symbol {
        map.insert("function".into(), symbol.clone().into());
    }
    Value::Object(map)
}

fn debug_image_json(image: &DebugImage) -> Value {
    let mut map = Map::new();
    map.insert("type".into(), "macho".into());
    map.insert("debug_id".into(), image.uuid.clone().into());
    map.insert("code_file".into(), image.name.clone().into());
    if image.base > 0 {
        map.insert("image_addr".into(), format!("0x{:x}", image.base).into());
    }
    if image.size > 0 {
        map.insert("image_size".into(), image.size.into());
    }
    if let Some(arch) = &image.arch {
        map.insert("arch".into(), arch.clone().into());
    }
    Value::Object(map)
}

fn is_in_app_rust(symbol: &str) -> bool {
    symbol.starts_with("stanene_browser::")
        || symbol.starts_with("gpui_cef::")
        || symbol.starts_with("stanene_agent::")
}

/// Builds the Sentry event JSON payload from a scrubbed [`Summary`].
pub(crate) fn event_payload(summary: &Summary, event_id: &str, timestamp: u64) -> Value {
    let is_native = !summary.native_frames.is_empty();
    let platform = if is_native { "native" } else { "rust" };
    // Sentry expects stack frames ordered bottom-to-top (caller before callee).
    let frames: Vec<Value> = if is_native {
        summary
            .native_frames
            .iter()
            .rev()
            .map(native_frame_json)
            .collect()
    } else {
        summary
            .frames
            .iter()
            .rev()
            .map(|symbol| {
                json!({
                    "function": symbol,
                    "in_app": is_in_app_rust(symbol),
                })
            })
            .collect()
    };
    let value = match (summary.detail.as_str(), summary.cause) {
        ("", Some(cause)) => cause.to_string(),
        (detail, Some(cause)) => format!("{detail} ({cause})"),
        (detail, None) if !detail.is_empty() => detail.to_string(),
        _ => summary.kind.clone(),
    };
    let mut event = Map::new();
    event.insert("event_id".into(), event_id.into());
    event.insert("timestamp".into(), timestamp.into());
    event.insert("platform".into(), platform.into());
    event.insert("level".into(), "fatal".into());
    event.insert(
        "release".into(),
        format!("{}@{}", crate::brand::IDENTIFIER, env!("CARGO_PKG_VERSION")).into(),
    );
    event.insert(
        "contexts".into(),
        json!({
            "os": {
                "name": "macOS",
                "version": crate::telemetry::os_version(),
            },
            "device": {
                "arch": std::env::consts::ARCH,
            },
            "app": {
                "app_version": env!("CARGO_PKG_VERSION"),
            },
        }),
    );
    event.insert(
        "exception".into(),
        json!({
            "values": [{
                "type": summary.kind,
                "value": value,
                "mechanism": { "type": "generic", "handled": false },
                "stacktrace": { "frames": frames },
            }]
        }),
    );
    if !summary.debug_images.is_empty() {
        let images: Vec<Value> = summary.debug_images.iter().map(debug_image_json).collect();
        event.insert("debug_meta".into(), json!({ "images": images }));
    }
    Value::Object(event)
}

fn envelope(dsn: &Dsn, summary: &Summary, event_id: &str, timestamp: u64) -> String {
    let header = json!({
        "event_id": event_id,
        "dsn": dsn.raw,
        "sent_at": rfc3339_utc(timestamp),
    });
    let item_header = json!({
        "type": "event",
        "content_type": "application/json",
    });
    let payload = event_payload(summary, event_id, timestamp);
    format!("{header}\n{item_header}\n{payload}\n")
}

fn send(dsn: &Dsn, summary: &Summary, timestamp: u64) -> Result<(), String> {
    let body = envelope(dsn, summary, &event_id(), timestamp);
    ureq::AgentBuilder::new()
        .timeout(SEND_TIMEOUT)
        .build()
        .post(&dsn.envelope_url)
        .set("Content-Type", "application/x-sentry-envelope")
        .set("X-Sentry-Auth", &dsn.auth_header())
        .send_string(&body)
        .map_err(|error| error.to_string())?;
    log::debug!("sent crash report to Sentry");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const SAMPLE_DSN: &str = "https://pubkey1111111111@o12345.ingest.de.sentry.io/67890";

    #[test]
    fn dsn_parses_envelope_endpoint_and_rejects_secrets_or_http() {
        let parsed = Dsn::parse(SAMPLE_DSN).unwrap();
        assert_eq!(
            parsed.envelope_url,
            "https://o12345.ingest.de.sentry.io/api/67890/envelope/"
        );
        assert!(parsed.auth_header().contains("sentry_key=pubkey1111111111"));

        let prefixed = Dsn::parse("https://abc123@sentry.example/sub/42").unwrap();
        assert_eq!(
            prefixed.envelope_url,
            "https://sentry.example/sub/api/42/envelope/"
        );

        for bad in [
            "",
            "http://abc@o1.ingest.sentry.io/1",
            "https://abc:secret@o1.ingest.sentry.io/1",
            "https://o1.ingest.sentry.io/1",
            "https://abc@o1.ingest.sentry.io/abc",
            "https://abc@o1.ingest.sentry.io/1?foo=bar",
        ] {
            assert_eq!(Dsn::parse(bad), None, "{bad}");
        }
    }

    #[test]
    fn native_ips_report_builds_symbolicable_sentry_envelope() {
        let body = json!({
            "exception": { "type": "EXC_BAD_ACCESS", "signal": "SIGSEGV" },
            "faultingThread": 0,
            "threads": [{
                "triggered": true,
                "frames": [
                    { "imageIndex": 1, "imageOffset": 0x1000 },
                    { "imageIndex": 0, "imageOffset": 0x200, "symbol": "on_tick" }
                ]
            }],
            "usedImages": [
                {
                    "name": "stanene-browser",
                    "uuid": "6d594574-a585-366e-aeb1-d648115bbd6c",
                    "base": 0x102940000u64,
                    "size": 20987904u64,
                    "arch": "arm64",
                    "path": "/Users/alice/Applications/Stanene Browser.app/Contents/MacOS/stanene-browser"
                },
                {
                    "name": "Chromium Embedded Framework",
                    "uuid": "4c4c4424-5555-3144-a14b-8b27c5bb2750",
                    "base": 0x129604000u64,
                    "size": 228769792u64,
                    "arch": "arm64"
                }
            ]
        });
        let text = format!("{{\"app_name\":\"stanene-browser\"}}\n{body}");
        let summary = Summary::from_system_report(&text).unwrap();
        let dsn = Dsn::parse(SAMPLE_DSN).unwrap();
        let raw = envelope(
            &dsn,
            &summary,
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            1_793_549_465,
        );
        let lines: Vec<&str> = raw.lines().collect();
        assert_eq!(lines.len(), 3);
        let header: Value = serde_json::from_str(lines[0]).unwrap();
        assert_eq!(header["sent_at"], "2026-11-01T16:11:05Z");
        let event: Value = serde_json::from_str(lines[2]).unwrap();
        assert_eq!(event["platform"], "native");
        assert!(event.get("user").is_none());
        let frames = event["exception"]["values"][0]["stacktrace"]["frames"]
            .as_array()
            .unwrap();
        assert_eq!(frames.len(), 2);
        // Bottom-to-top: caller (stanene-browser) first, crashing frame (CEF) last.
        assert_eq!(frames[0]["package"], "stanene-browser");
        assert_eq!(frames[0]["in_app"], true);
        assert_eq!(frames[0]["instruction_addr"], "0x102940200");
        assert_eq!(frames[1]["package"], "Chromium Embedded Framework");
        assert_eq!(frames[1]["in_app"], false);
        assert_eq!(frames[1]["instruction_addr"], "0x129605000");
        let images = event["debug_meta"]["images"].as_array().unwrap();
        assert_eq!(images.len(), 2);
        assert_eq!(images[0]["type"], "macho");
        assert_eq!(
            images[0]["debug_id"],
            "4c4c4424-5555-3144-a14b-8b27c5bb2750"
        );
        assert!(!raw.contains("alice"));
    }

    #[test]
    fn unconfigured_build_does_not_report_sentry_available() {
        assert!(!available());
    }
}

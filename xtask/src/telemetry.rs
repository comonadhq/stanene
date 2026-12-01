//! Public PostHog and Sentry ingest settings. They live in `telemetry.json`
//! beside this crate and only go into releases signed by `team_id`: dev builds,
//! builds from source and forks have none and send nothing.

use anyhow::{bail, Context};

use crate::bundle::Signing;

/// What the browser reads with `option_env!`.
pub const KEY_VAR: &str = "STANENE_POSTHOG_KEY";
pub const HOST_VAR: &str = "STANENE_POSTHOG_HOST";
pub const SENTRY_DSN_VAR: &str = "STANENE_SENTRY_DSN";

#[derive(Debug, PartialEq)]
pub struct PostHogConfig {
    pub key: String,
    pub host: String,
}

#[derive(Debug, PartialEq)]
pub struct TelemetryConfig {
    pub posthog: Option<PostHogConfig>,
    pub sentry_dsn: Option<String>,
    /// The Apple team whose releases these settings are for.
    pub team_id: String,
}

fn validate_sentry_dsn(dsn: &str) -> anyhow::Result<()> {
    let Some(rest) = dsn.strip_prefix("https://") else {
        bail!("sentry_dsn must start with https://");
    };
    if rest.chars().any(char::is_whitespace) || rest.contains(['?', '#']) {
        bail!("sentry_dsn must not contain whitespace, query, or fragment");
    }
    let Some((auth, host_and_path)) = rest.split_once('@') else {
        bail!("sentry_dsn must include a public key before @");
    };
    if auth.contains(':') {
        bail!("sentry_dsn must use a public key only, never a secret");
    }
    if auth.is_empty() || !auth.bytes().all(|b| b.is_ascii_alphanumeric()) {
        bail!("sentry_dsn public key must be ASCII alphanumeric");
    }
    let Some((host, path)) = host_and_path.split_once('/') else {
        bail!("sentry_dsn must include a project id path");
    };
    if host.is_empty() || host.contains('@') {
        bail!("sentry_dsn host is invalid");
    }
    let project_id = path.trim_end_matches('/').rsplit('/').next().unwrap_or("");
    if project_id.is_empty() || !project_id.bytes().all(|b| b.is_ascii_digit()) {
        bail!("sentry_dsn project id must be numeric");
    }
    Ok(())
}

fn parse(text: &str) -> anyhow::Result<Option<TelemetryConfig>> {
    let config: serde_json::Value = serde_json::from_str(text)?;
    let field = |name: &str| config[name].as_str().unwrap_or_default().trim().to_string();
    let (key, host, dsn) = (
        field("posthog_key"),
        field("posthog_host"),
        field("sentry_dsn"),
    );
    if key.is_empty() && dsn.is_empty() {
        return Ok(None);
    }
    let team_id = crate::updates::team_id(&field("team_id"))?;
    let posthog = if key.is_empty() {
        None
    } else {
        if !key.starts_with("phc_") {
            bail!("posthog_key should be a project key, starting with phc_");
        }
        if !host.starts_with("https://") || host.len() <= "https://".len() {
            bail!("posthog_host must be https, not {host:?}");
        }
        Some(PostHogConfig { key, host })
    };
    let sentry_dsn = if dsn.is_empty() {
        None
    } else {
        validate_sentry_dsn(&dsn)?;
        Some(dsn)
    };
    Ok(Some(TelemetryConfig {
        posthog,
        sentry_dsn,
        team_id,
    }))
}

pub fn configured() -> anyhow::Result<Option<TelemetryConfig>> {
    parse(include_str!("../telemetry.json")).context("xtask/telemetry.json")
}

/// The config a build signed so gets, if any, and a line saying why.
fn decide(config: Option<TelemetryConfig>, signing: &Signing) -> (Option<TelemetryConfig>, String) {
    let Some(config) = config else {
        return (
            None,
            "Telemetry: off, xtask/telemetry.json has no keys".into(),
        );
    };
    match signing.refusal(&config.team_id) {
        Some(why) => (None, format!("Telemetry: off, {why}")),
        None => {
            let mut parts = Vec::new();
            if let Some(posthog) = &config.posthog {
                parts.push(format!("PostHog ({})", posthog.host));
            }
            if config.sentry_dsn.is_some() {
                parts.push("Sentry".into());
            }
            let line = format!("Telemetry: on, {}", parts.join(" + "));
            (Some(config), line)
        }
    }
}

/// What goes into a build signed so, said out loud.
pub fn for_build(config: Option<TelemetryConfig>, signing: &Signing) -> Option<TelemetryConfig> {
    let (config, line) = decide(config, signing);
    println!("{line}");
    config
}

#[cfg(test)]
mod tests {
    use super::*;

    const TEAM: &str = r#""team_id": "2NXKTJVY86""#;
    const DSN: &str = "https://0123456789abcdef@o12345.ingest.de.sentry.io/67890";

    fn config(key: &str, host: &str, dsn: &str) -> String {
        format!(
            r#"{{"posthog_key": "{key}", "posthog_host": "{host}", "sentry_dsn": "{dsn}", {TEAM}}}"#
        )
    }

    #[test]
    fn no_key_turns_it_off() {
        let text =
            r#"{"posthog_key": "", "posthog_host": "https://eu.i.posthog.com", "sentry_dsn": ""}"#;
        assert_eq!(parse(text).unwrap(), None);
    }

    #[test]
    fn a_key_needs_an_https_host() {
        assert!(parse(&config("phc_x", "http://x", "")).is_err());
        let parsed = parse(&config("phc_x", "https://x", "")).unwrap().unwrap();
        assert_eq!(
            parsed.posthog,
            Some(PostHogConfig {
                key: "phc_x".into(),
                host: "https://x".into(),
            })
        );
        assert_eq!(parsed.sentry_dsn, None);
        assert_eq!(parsed.team_id, "2NXKTJVY86");
    }

    #[test]
    fn a_personal_key_is_refused() {
        assert!(parse(&config("phx_x", "https://x", "")).is_err());
    }

    #[test]
    fn sentry_dsn_must_be_https_public_key_only() {
        let parsed = parse(&config("", "", DSN)).unwrap().unwrap();
        assert_eq!(parsed.posthog, None);
        assert_eq!(parsed.sentry_dsn.as_deref(), Some(DSN));
        for bad in [
            "http://abc@o1.ingest.sentry.io/1",
            "https://abc:secret@o1.ingest.sentry.io/1",
            "https://o1.ingest.sentry.io/1",
            "https://abc@o1.ingest.sentry.io/notanumber",
            "https://abc@o1.ingest.sentry.io/1?x=1",
        ] {
            assert!(parse(&config("", "", bad)).is_err(), "{bad}");
        }
    }

    #[test]
    fn a_key_needs_the_team_it_is_for() {
        assert!(parse(r#"{"posthog_key": "phc_x", "posthog_host": "https://x"}"#).is_err());
        assert!(parse(&format!(r#"{{"sentry_dsn": "{DSN}"}}"#)).is_err());
    }

    #[test]
    fn only_a_release_signed_by_that_team_gets_the_key() {
        let ours = || parse(&config("phc_x", "https://x", DSN)).unwrap();
        let (given, line) = decide(ours(), &Signing::Team("2NXKTJVY86".into()));
        assert!(given.is_some(), "{line}");
        assert!(
            line.contains("PostHog") && line.contains("Sentry"),
            "{line}"
        );
        let (given, line) = decide(ours(), &Signing::Team("ABCDE12345".into()));
        assert!(given.is_none());
        assert!(line.contains("ABCDE12345"), "{line}");
        assert!(decide(ours(), &Signing::Unsigned).0.is_none());
        assert!(decide(ours(), &Signing::Unknown).0.is_none());
    }

    #[test]
    fn the_checked_in_config_is_usable() {
        let updates = crate::updates::configured().unwrap().unwrap();
        let config = configured()
            .unwrap()
            .expect("xtask/telemetry.json must be configured");
        assert_eq!(config.team_id, updates.team_id());
        assert_eq!(config.team_id, "2NXKTJVY86");
        let dsn = config
            .sentry_dsn
            .as_deref()
            .expect("xtask/telemetry.json must include a Sentry DSN");
        assert!(
            dsn.ends_with("@o4512322505080832.ingest.de.sentry.io/4512525621788752"),
            "checked-in sentry_dsn must target EU comonad / stanene-browser, got {dsn}"
        );
    }
}

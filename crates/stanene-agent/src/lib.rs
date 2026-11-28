//! How an agent outside Stanene reaches the browser.
//!
//! Stanene has no AI in it. When the person turns on Settings › Agents, it
//! listens on a Unix socket in its profile folder, and an agent such as
//! Claude Code runs `stanene mcp`, which speaks MCP to the agent and this
//! crate's [`protocol`] to Stanene. See `docs/agents.md`.
//!
//! - [`protocol`]: the lines both ends exchange, and where the socket is.
//! - [`socket`]: the checks both ends make on the socket and on each other.
//! - [`client`]: one connection to Stanene, for `stanene mcp` and `stanene call`.
//! - [`mcp`] and [`tools`]: the MCP server, and the tools it offers.

#[cfg(unix)]
pub mod client;
#[cfg(unix)]
pub mod mcp;
pub mod protocol;
#[cfg(unix)]
pub mod socket;
pub mod tools;

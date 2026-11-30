//! Reading a page and acting in it for an agent, over the DevTools pipe.
//!
//! Everything here blocks until Chromium answers, so it runs off the main
//! thread. Each call attaches to the page, does its work and lets go: nothing
//! is held between an agent's calls but its refs, which `super` keeps.
//!
//! An agent cannot run script of its own in a page. The few functions run
//! here are fixed, and what an agent passes reaches them as arguments, never
//! as code.

use std::{
    collections::HashSet,
    thread,
    time::{Duration, Instant},
};

use gpui_cef::devtools::Session;
use serde_json::{json, Value};

use super::snapshot::{self, Options, Snapshot};

/// How long one DevTools command gets.
const ANSWER: Duration = Duration::from_secs(10);
/// How often `wait` looks again.
const LOOK_AGAIN: Duration = Duration::from_millis(150);
/// The most text `read` gives back, in characters.
const MAX_READ: usize = 60_000;

/// Why something did not happen, in a way an agent can act on.
#[derive(Debug, PartialEq)]
pub enum Trouble {
    /// The element is under something else, described here.
    Covered(String),
    /// The element is no longer in the page.
    Gone,
    /// Anything else.
    Failed(String),
}

impl From<String> for Trouble {
    fn from(message: String) -> Self {
        Self::Failed(message)
    }
}

/// A page, for the length of one of an agent's calls.
pub struct Page {
    session: Session,
}

impl Page {
    /// Attaches to the page with DevTools target `target`.
    pub fn attach(target: &str) -> Result<Self, String> {
        Ok(Self {
            session: Session::attach(target)?,
        })
    }

    fn call(&self, method: &str, params: Value) -> Result<Value, String> {
        self.session.call(method, params, ANSWER)
    }

    /// What names the document showing. It changes when the page goes
    /// somewhere else, which is when refs into it stop meaning anything.
    pub fn document(&self) -> Result<String, String> {
        let tree = self.call("Page.getFrameTree", json!({}))?;
        tree["frameTree"]["frame"]["loaderId"]
            .as_str()
            .map(str::to_string)
            .ok_or_else(|| "the page has no document".to_string())
    }

    /// The page as an agent reads it: all of it, or the part under the first
    /// element matching `selector`.
    pub fn snapshot(&self, interactive: bool, selector: Option<&str>) -> Result<Snapshot, String> {
        let tree = self.call("Accessibility.getFullAXTree", json!({}))?;
        let nodes = tree["nodes"].as_array().cloned().unwrap_or_default();
        let nodes = match selector {
            Some(selector) => under(&nodes, self.find(selector)?),
            None => nodes,
        };
        let options = Options {
            interactive,
            ..Options::default()
        };
        let secret = self.secret_fields().map_err(|error| {
            format!("The page's fields could not be checked for secrets: {error}")
        })?;
        Ok(snapshot::build(&nodes, &secret, options))
    }

    /// The first element matching a CSS selector.
    fn find(&self, selector: &str) -> Result<i64, String> {
        let document = self.call("DOM.getDocument", json!({ "depth": 0 }))?;
        let root = document["root"]["nodeId"].as_i64().unwrap_or(0);
        let found = self.call(
            "DOM.querySelector",
            json!({ "nodeId": root, "selector": selector }),
        )?;
        let node = found["nodeId"].as_i64().filter(|node| *node != 0);
        let node = node.ok_or_else(|| format!("Nothing on the page matches `{selector}`."))?;
        let described = self.call("DOM.describeNode", json!({ "nodeId": node }))?;
        described["node"]["backendNodeId"]
            .as_i64()
            .ok_or_else(|| "the element has no id".to_string())
    }

    /// The fields whose values an agent is never shown: passwords, cards and
    /// one-time codes, in the page and in the frames and shadow trees in it.
    ///
    /// A page whose elements cannot be listed fails here, and so has no
    /// snapshot: better none than one that may show a card number.
    fn secret_fields(&self) -> Result<HashSet<i64>, String> {
        // Listing elements needs this, and it is forgotten with the session.
        self.call("DOM.enable", json!({}))?;
        let listed = self.call(
            "DOM.getFlattenedDocument",
            json!({ "depth": -1, "pierce": true }),
        )?;
        let nodes = listed["nodes"].as_array().map(Vec::as_slice).unwrap_or(&[]);
        Ok(nodes
            .iter()
            .filter(|node| is_secret_field(node))
            .filter_map(|node| node["backendNodeId"].as_i64())
            .collect())
    }

    /// The middle of an element, in the page's view, after bringing it into
    /// view.
    fn middle_of(&self, node: i64) -> Result<(f64, f64), Trouble> {
        self.call(
            "DOM.scrollIntoViewIfNeeded",
            json!({ "backendNodeId": node }),
        )
        .map_err(gone_or_failed)?;
        let quads = self
            .call("DOM.getContentQuads", json!({ "backendNodeId": node }))
            .map_err(gone_or_failed)?;
        let quad = quads["quads"]
            .as_array()
            .and_then(|quads| quads.first())
            .and_then(Value::as_array)
            .filter(|quad| quad.len() == 8);
        let Some(quad) = quad else {
            return Err(Trouble::Failed(
                "The element takes up no room on the page, so there is nowhere to click it.".into(),
            ));
        };
        let at = |index: usize| quad[index].as_f64().unwrap_or(0.);
        let x = (at(0) + at(2) + at(4) + at(6)) / 4.;
        let y = (at(1) + at(3) + at(5) + at(7)) / 4.;
        Ok((x, y))
    }

    /// What is on top at a point, if it is not `node`, something inside it,
    /// or something it is inside.
    fn cover_at(&self, node: i64, (x, y): (f64, f64)) -> Result<Option<String>, Trouble> {
        let hit = self.call(
            "DOM.getNodeForLocation",
            json!({ "x": x.round() as i64, "y": y.round() as i64, "includeUserAgentShadowDOM": true }),
        );
        // Nothing there to hit, as outside the view: let the click say.
        let Some(hit) = hit.ok().and_then(|hit| hit["backendNodeId"].as_i64()) else {
            return Ok(None);
        };
        if hit == node {
            return Ok(None);
        }
        let target = self.object_of(node)?;
        let Ok(other) = self.object_of(hit) else {
            return Ok(None);
        };
        let answer = self.run_on(
            &target,
            "function(hit) {
                const inside = (outer, inner) => {
                    for (let node = inner; node; node = node.parentNode || node.host) {
                        if (node === outer) return true;
                    }
                    return false;
                };
                if (inside(this, hit) || inside(hit, this)) return '';
                const element = hit.nodeType === 1 ? hit : hit.parentElement;
                if (!element) return '';
                const text = (element.innerText || element.getAttribute('aria-label') || '')
                    .trim().replace(/\\s+/g, ' ').slice(0, 80);
                const name = element.tagName.toLowerCase()
                    + (element.id ? '#' + element.id : '');
                return text ? name + ' \"' + text + '\"' : name;
            }",
            &[json!({ "objectId": other })],
        )?;
        Ok(answer
            .as_str()
            .filter(|cover| !cover.is_empty())
            .map(str::to_string))
    }

    /// The JavaScript object for an element, to run one of our functions on.
    fn object_of(&self, node: i64) -> Result<String, Trouble> {
        let resolved = self
            .call("DOM.resolveNode", json!({ "backendNodeId": node }))
            .map_err(gone_or_failed)?;
        resolved["object"]["objectId"]
            .as_str()
            .map(str::to_string)
            .ok_or(Trouble::Gone)
    }

    /// Runs one of the functions in this file with an element as `this`.
    fn run_on(&self, object: &str, function: &str, arguments: &[Value]) -> Result<Value, Trouble> {
        let answer = self.call(
            "Runtime.callFunctionOn",
            json!({
                "objectId": object,
                "functionDeclaration": function,
                "arguments": arguments,
                "returnByValue": true,
            }),
        )?;
        if let Some(thrown) = answer.get("exceptionDetails") {
            let why = thrown["exception"]["description"]
                .as_str()
                .or(thrown["text"].as_str())
                .unwrap_or("the page refused");
            return Err(Trouble::Failed(why.to_string()));
        }
        Ok(answer["result"]["value"].clone())
    }

    fn mouse(&self, kind: &str, (x, y): (f64, f64), more: Value) -> Result<(), String> {
        let mut event = json!({ "type": kind, "x": x, "y": y });
        if let (Some(event), Some(more)) = (event.as_object_mut(), more.as_object()) {
            event.extend(more.clone());
        }
        self.call("Input.dispatchMouseEvent", event).map(|_| ())
    }

    /// Where to click an element: its middle, once it is in view. Fails if
    /// something covers it there.
    pub fn aim(&self, node: i64) -> Result<(f64, f64), Trouble> {
        let at = self.middle_of(node)?;
        match self.cover_at(node, at)? {
            Some(cover) => Err(Trouble::Covered(cover)),
            None => Ok(at),
        }
    }

    /// The middle of an element, once it is in view, whatever is over it.
    pub fn middle(&self, node: i64) -> Result<(f64, f64), Trouble> {
        self.middle_of(node)
    }

    /// Clicks at a point of the page's view, as [`Self::aim`] gave it.
    pub fn click_at(&self, at: (f64, f64), button: &str, double: bool) -> Result<(), Trouble> {
        self.mouse("mouseMoved", at, json!({}))?;
        for count in 1..=if double { 2 } else { 1 } {
            let press = json!({ "button": button, "clickCount": count });
            self.mouse("mousePressed", at, press.clone())?;
            self.mouse("mouseReleased", at, press)?;
        }
        Ok(())
    }

    /// Moves the pointer to a point of the page's view.
    pub fn hover_at(&self, at: (f64, f64)) -> Result<(), Trouble> {
        Ok(self.mouse("mouseMoved", at, json!({}))?)
    }

    /// Brings an element into view.
    pub fn scroll_to(&self, node: i64) -> Result<(), Trouble> {
        self.middle_of(node).map(|_| ())
    }

    /// Scrolls the page by `(dx, dy)` pixels, as a wheel over its middle
    /// would.
    pub fn scroll_by(&self, dx: f64, dy: f64) -> Result<(), Trouble> {
        let metrics = self.call("Page.getLayoutMetrics", json!({}))?;
        let view = &metrics["cssVisualViewport"];
        let middle = (
            view["clientWidth"].as_f64().unwrap_or(800.) / 2.,
            view["clientHeight"].as_f64().unwrap_or(600.) / 2.,
        );
        Ok(self.mouse("mouseWheel", middle, json!({ "deltaX": dx, "deltaY": dy }))?)
    }

    /// Types into an element, or into whatever has the keyboard.
    pub fn type_text(
        &self,
        node: Option<i64>,
        text: &str,
        clear: bool,
        submit: bool,
    ) -> Result<(), Trouble> {
        if let Some(node) = node {
            self.middle_of(node)?;
            self.call("DOM.focus", json!({ "backendNodeId": node }))
                .map_err(|_| {
                    Trouble::Failed(
                        "That element can't be typed in: it doesn't take the keyboard.".into(),
                    )
                })?;
            if clear {
                let object = self.object_of(node)?;
                self.run_on(
                    &object,
                    "function() {
                        if (typeof this.select === 'function') this.select();
                        else document.execCommand('selectAll', false, null);
                    }",
                    &[],
                )?;
                self.press("Backspace", &[])?;
            }
        }
        self.call("Input.insertText", json!({ "text": text }))?;
        if submit {
            self.press("Enter", &[])?;
        }
        Ok(())
    }

    /// Presses a key, with modifiers held.
    pub fn press(&self, key: &str, modifiers: &[String]) -> Result<(), Trouble> {
        let Some(key) = Key::named(key) else {
            return Err(Trouble::Failed(format!(
                "There is no key called {key:?}. Use a name such as Enter, Escape, Tab, \
                 Backspace, ArrowDown, PageDown or Space, or a single character."
            )));
        };
        let mut held = 0;
        for modifier in modifiers {
            held |= match modifier.as_str() {
                "alt" => 1,
                "control" => 2,
                "meta" => 4,
                "shift" => 8,
                _ => 0,
            };
        }
        let mut event = json!({
            "key": key.key,
            "code": key.code,
            "windowsVirtualKeyCode": key.virtual_key,
            "nativeVirtualKeyCode": key.virtual_key,
            "modifiers": held,
        });
        // With Control, Option or Command held, a key is a shortcut and
        // writes nothing.
        let writes = key.text.filter(|_| held & 0b111 == 0);
        let down = match writes {
            Some(text) => {
                event["text"] = json!(text);
                "keyDown"
            }
            None => "rawKeyDown",
        };
        event["type"] = json!(down);
        self.call("Input.dispatchKeyEvent", event.clone())?;
        event["type"] = json!("keyUp");
        if let Some(event) = event.as_object_mut() {
            event.remove("text");
        }
        self.call("Input.dispatchKeyEvent", event)?;
        Ok(())
    }

    /// Chooses the options of a select element whose value or label is one
    /// of `wanted`, and says which were chosen.
    pub fn select(&self, node: i64, wanted: &[String]) -> Result<Vec<String>, Trouble> {
        let object = self.object_of(node)?;
        let chosen = self.run_on(
            &object,
            "function(wanted) {
                if (!(this instanceof HTMLSelectElement)) return null;
                const chosen = [];
                for (const option of this.options) {
                    const pick = wanted.includes(option.value) || wanted.includes(option.label.trim());
                    if (this.multiple) option.selected = pick;
                    else if (pick && chosen.length === 0) this.value = option.value;
                    if (pick) chosen.push(option.label.trim() || option.value);
                }
                if (chosen.length === 0) return [];
                this.dispatchEvent(new Event('input', { bubbles: true }));
                this.dispatchEvent(new Event('change', { bubbles: true }));
                return this.multiple ? chosen : chosen.slice(0, 1);
            }",
            &[json!({ "value": wanted })],
        )?;
        match chosen.as_array() {
            None => Err(Trouble::Failed(
                "That isn't a select element. Click it, and then click the choice it shows.".into(),
            )),
            Some(chosen) if chosen.is_empty() => Err(Trouble::Failed(
                "None of its options has such a value or label. Take a snapshot to see them."
                    .into(),
            )),
            Some(chosen) => Ok(chosen
                .iter()
                .filter_map(Value::as_str)
                .map(str::to_string)
                .collect()),
        }
    }

    /// One of the fixed questions this file asks a page.
    fn ask(&self, expression: &str) -> Result<Value, String> {
        let answer = self.call(
            "Runtime.evaluate",
            json!({ "expression": expression, "returnByValue": true }),
        )?;
        Ok(answer["result"]["value"].clone())
    }

    /// The page's address.
    pub fn address(&self) -> Result<String, String> {
        let address = self.ask("location.href")?;
        Ok(address.as_str().unwrap_or_default().to_string())
    }

    /// Waits until the page has loaded, shows `value` somewhere in its text,
    /// or has `value` in its address. Returns `Ok(None)` if `still_live` turns
    /// false before the condition is met.
    pub fn wait_while(
        &self,
        what: Wait,
        value: &str,
        timeout: Duration,
        still_live: impl Fn() -> bool,
    ) -> Result<Option<bool>, String> {
        // The value goes in as a string of JSON, which is one of JavaScript.
        let value = Value::from(value).to_string();
        let question = match what {
            Wait::Load => "document.readyState === 'complete'".to_string(),
            // A page that was just made is an empty one, complete at once,
            // until it starts for where it was sent.
            Wait::Arrival => {
                "location.href !== 'about:blank' && document.readyState === 'complete'".to_string()
            }
            Wait::Text => format!("!!document.body && document.body.innerText.includes({value})"),
            Wait::Url => format!("location.href.includes({value})"),
        };
        Ok(poll_until(timeout, LOOK_AGAIN, still_live, || {
            self.ask(&question).ok().and_then(|answer| answer.as_bool()) == Some(true)
        }))
    }

    /// The page's text, for reading, with its title and address.
    pub fn read(&self) -> Result<String, String> {
        let page = self.ask(
            "({ title: document.title, url: location.href, \
               text: document.body ? document.body.innerText : '' })",
        )?;
        let text = page["text"].as_str().unwrap_or_default().trim();
        let mut shown: String = text.chars().take(MAX_READ).collect();
        if shown.len() < text.len() {
            shown.push_str("\n… (the page goes on; this is the first part of it)");
        }
        Ok(format!(
            "{}\n{}\n\n{}",
            page["title"].as_str().unwrap_or_default(),
            page["url"].as_str().unwrap_or_default(),
            shown
        ))
    }

    /// A PNG of what the page shows, of the whole page, or of one element,
    /// as base64.
    pub fn screenshot(&self, node: Option<i64>, full_page: bool) -> Result<String, Trouble> {
        let mut params = json!({ "format": "png" });
        if let Some(node) = node {
            self.middle_of(node)?;
            let model = self
                .call("DOM.getBoxModel", json!({ "backendNodeId": node }))
                .map_err(gone_or_failed)?;
            let border = model["model"]["border"]
                .as_array()
                .cloned()
                .unwrap_or_default();
            let at = |index: usize| border.get(index).and_then(Value::as_f64).unwrap_or(0.);
            let metrics = self.call("Page.getLayoutMetrics", json!({}))?;
            let view = &metrics["cssVisualViewport"];
            let scrolled = |key: &str| view[key].as_f64().unwrap_or(0.);
            params["clip"] = json!({
                "x": at(0) + scrolled("pageX"),
                "y": at(1) + scrolled("pageY"),
                "width": (at(2) - at(0)).max(1.),
                "height": (at(5) - at(1)).max(1.),
                "scale": 1,
            });
        } else if full_page {
            params["captureBeyondViewport"] = json!(true);
        }
        let shot = self.call("Page.captureScreenshot", params)?;
        shot["data"]
            .as_str()
            .map(str::to_string)
            .ok_or_else(|| Trouble::Failed("Chromium gave no picture".into()))
    }
}

/// What `wait` waits for.
#[derive(Clone, Copy)]
pub enum Wait {
    Load,
    /// Loaded, somewhere other than the empty page a tab starts on.
    Arrival,
    Text,
    Url,
}

fn poll_until(
    timeout: Duration,
    step: Duration,
    still_live: impl Fn() -> bool,
    mut ready: impl FnMut() -> bool,
) -> Option<bool> {
    let until = Instant::now() + timeout;
    loop {
        if !still_live() {
            return None;
        }
        if ready() {
            return Some(true);
        }
        if Instant::now() >= until {
            return Some(false);
        }
        thread::sleep(step);
    }
}

/// A failure of a command that names an element: most often because the
/// element has gone from the page.
fn gone_or_failed(message: String) -> Trouble {
    let lost = [
        "No node with given id",
        "Could not find node",
        "does not belong to the document",
        "Node is detached from document",
    ];
    if lost.iter().any(|sign| message.contains(sign)) {
        Trouble::Gone
    } else {
        Trouble::Failed(message)
    }
}

/// Whether a DOM node, as `DOM.getFlattenedDocument` lists it, is a field
/// whose value is a secret: a password, a card's details, a one-time code.
fn is_secret_field(node: &Value) -> bool {
    if !node["nodeName"]
        .as_str()
        .is_some_and(|name| name.eq_ignore_ascii_case("input"))
    {
        return false;
    }
    // Attributes come as a flat list: name, value, name, value.
    let attributes: Vec<&str> = node["attributes"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    let attribute = |name: &str| {
        attributes
            .chunks(2)
            .find(|pair| pair[0].eq_ignore_ascii_case(name))
            .and_then(|pair| pair.get(1))
            .map(|value| value.to_ascii_lowercase())
    };
    if attribute("type").as_deref() == Some("password") {
        return true;
    }
    attribute("autocomplete").is_some_and(|fill| {
        fill.split_whitespace().any(|token| {
            token.starts_with("cc-")
                || matches!(token, "one-time-code" | "current-password" | "new-password")
        })
    })
}

/// The accessibility nodes under the one for DOM node `root`, with that one
/// made the tree's root.
fn under(nodes: &[Value], root: i64) -> Vec<Value> {
    let Some(top) = nodes
        .iter()
        .find(|node| node["backendDOMNodeId"].as_i64() == Some(root))
    else {
        return Vec::new();
    };
    let mut kept = Vec::new();
    let mut wanted: Vec<String> = vec![top["nodeId"].as_str().unwrap_or_default().to_string()];
    let mut seen = HashSet::new();
    while let Some(id) = wanted.pop() {
        if !seen.insert(id.clone()) {
            continue;
        }
        let Some(node) = nodes
            .iter()
            .find(|node| node["nodeId"].as_str() == Some(&id))
        else {
            continue;
        };
        let children = node["childIds"].as_array().into_iter().flatten();
        wanted.extend(children.filter_map(Value::as_str).map(str::to_string));
        let mut node = node.clone();
        if kept.is_empty() {
            if let Some(top) = node.as_object_mut() {
                top.remove("parentId");
            }
        }
        kept.push(node);
    }
    kept
}

/// A key as DevTools wants it described.
struct Key {
    key: String,
    code: String,
    virtual_key: u32,
    /// What it writes, if anything.
    text: Option<String>,
}

impl Key {
    fn named(name: &str) -> Option<Self> {
        let plain = |key: &str, code: &str, virtual_key: u32, text: Option<&str>| {
            Some(Self {
                key: key.to_string(),
                code: code.to_string(),
                virtual_key,
                text: text.map(str::to_string),
            })
        };
        match name {
            "Enter" | "Return" => plain("Enter", "Enter", 13, Some("\r")),
            "Tab" => plain("Tab", "Tab", 9, None),
            "Escape" | "Esc" => plain("Escape", "Escape", 27, None),
            "Backspace" => plain("Backspace", "Backspace", 8, None),
            "Delete" => plain("Delete", "Delete", 46, None),
            "Space" | " " => plain(" ", "Space", 32, Some(" ")),
            "ArrowLeft" => plain("ArrowLeft", "ArrowLeft", 37, None),
            "ArrowUp" => plain("ArrowUp", "ArrowUp", 38, None),
            "ArrowRight" => plain("ArrowRight", "ArrowRight", 39, None),
            "ArrowDown" => plain("ArrowDown", "ArrowDown", 40, None),
            "PageUp" => plain("PageUp", "PageUp", 33, None),
            "PageDown" => plain("PageDown", "PageDown", 34, None),
            "End" => plain("End", "End", 35, None),
            "Home" => plain("Home", "Home", 36, None),
            _ => {
                let mut characters = name.chars();
                let (Some(character), None) = (characters.next(), characters.next()) else {
                    return None;
                };
                if character.is_control() {
                    return None;
                }
                let upper = character.to_ascii_uppercase();
                let (code, virtual_key) = match upper {
                    'A'..='Z' => (format!("Key{upper}"), upper as u32),
                    '0'..='9' => (format!("Digit{upper}"), upper as u32),
                    _ => (String::new(), 0),
                };
                Some(Self {
                    key: character.to_string(),
                    code,
                    virtual_key,
                    text: Some(character.to_string()),
                })
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn input(attributes: &[&str]) -> Value {
        json!({ "nodeName": "INPUT", "backendNodeId": 7, "attributes": attributes })
    }

    #[test]
    fn passwords_cards_and_codes_are_secret() {
        assert!(is_secret_field(&input(&["type", "password"])));
        assert!(is_secret_field(&input(&[
            "type",
            "text",
            "autocomplete",
            "cc-number"
        ])));
        assert!(is_secret_field(&input(&[
            "autocomplete",
            "section-pay CC-CSC"
        ])));
        assert!(is_secret_field(&input(&["autocomplete", "one-time-code"])));
        assert!(is_secret_field(&input(&[
            "type",
            "text",
            "autocomplete",
            "new-password"
        ])));
    }

    #[test]
    fn other_fields_are_not() {
        assert!(!is_secret_field(&input(&[
            "type",
            "text",
            "autocomplete",
            "email"
        ])));
        assert!(!is_secret_field(&input(&[])));
        // Named like a card field, but not an input.
        let div = json!({ "nodeName": "DIV", "attributes": ["autocomplete", "cc-number"] });
        assert!(!is_secret_field(&div));
    }

    #[test]
    fn a_part_of_the_tree_keeps_only_what_is_under_it() {
        let nodes = vec![
            json!({ "nodeId": "1", "childIds": ["2", "5"], "backendDOMNodeId": 10 }),
            json!({ "nodeId": "2", "parentId": "1", "childIds": ["3"], "backendDOMNodeId": 20 }),
            json!({ "nodeId": "3", "parentId": "2", "childIds": [], "backendDOMNodeId": 30 }),
            json!({ "nodeId": "5", "parentId": "1", "childIds": [], "backendDOMNodeId": 50 }),
        ];
        let part = under(&nodes, 20);
        let ids: Vec<_> = part
            .iter()
            .map(|node| node["nodeId"].as_str().unwrap())
            .collect();
        assert_eq!(ids, ["2", "3"]);
        assert!(part[0].get("parentId").is_none());
        assert!(under(&nodes, 99).is_empty());
    }

    #[test]
    fn keys_have_names_and_characters() {
        let enter = Key::named("Enter").unwrap();
        assert_eq!((enter.virtual_key, enter.text.as_deref()), (13, Some("\r")));
        let a = Key::named("a").unwrap();
        assert_eq!(
            (a.code.as_str(), a.virtual_key, a.text.as_deref()),
            ("KeyA", 65, Some("a"))
        );
        assert!(Key::named("ArrowDown").unwrap().text.is_none());
        assert!(Key::named("NoSuchKey").is_none());
        assert!(Key::named("").is_none());
    }

    #[test]
    fn an_element_that_has_gone_is_told_apart() {
        assert_eq!(
            gone_or_failed("No node with given id found".into()),
            Trouble::Gone
        );
        assert_eq!(
            gone_or_failed("Node is detached from document".into()),
            Trouble::Gone
        );
        assert_eq!(
            gone_or_failed("something else".into()),
            Trouble::Failed("something else".into())
        );
    }

    #[test]
    fn poll_until_stops_immediately_when_cancelled() {
        use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
        let live = AtomicBool::new(true);
        let calls = AtomicUsize::new(0);
        let result = poll_until(
            Duration::from_secs(60),
            Duration::from_millis(1),
            || live.load(Ordering::SeqCst),
            || {
                let n = calls.fetch_add(1, Ordering::SeqCst);
                if n == 1 {
                    live.store(false, Ordering::SeqCst);
                }
                false
            },
        );
        assert_eq!(result, None);
        assert_eq!(calls.load(Ordering::SeqCst), 2);
    }
}

//! Extension items in the page's right-click menu, and keyboard shortcuts.

use std::{cell::RefCell, collections::HashMap};

use gpui::{App, Context, Keystroke};
use gpui_cef::{ContextTarget, MenuEntry, MAX_MENU_COMMAND};
use serde_json::{json, Value};

use super::Hub;
use crate::{
    browser::BrowserWindow,
    extensions::{
        commands::Command,
        menus::{Choice, Menus},
    },
};

/// Where extension items start among a menu's command numbers. Below this is
/// the browser's own.
const FIRST_COMMAND: u32 = 1000;

thread_local! {
    /// Here rather than in the hub because a menu is built from a plain
    /// function, on the main thread, while CEF waits.
    static MENUS: RefCell<HashMap<Option<String>, Menus>> = RefCell::new(HashMap::new());
    /// What the numbers of the last menu shown stand for, and which profile built it.
    static SHOWN: RefCell<(Option<String>, Vec<Choice>)> = const { RefCell::new((None, Vec::new())) };
}

pub(super) fn update_menus<T>(profile: Option<String>, change: impl FnOnce(&mut Menus) -> T) -> T {
    MENUS.with(|menus| change(menus.borrow_mut().entry(profile).or_default()))
}

/// The rows extensions add to a right-click menu.
pub(in crate::browser) fn context_menu_items(target: &ContextTarget) -> Vec<MenuEntry> {
    let profile = target.profile.clone();
    let (entries, choices) = MENUS.with(|menus| {
        menus
            .borrow()
            .get(&profile)
            .map(|menus| menus.build(target, FIRST_COMMAND, MAX_MENU_COMMAND))
            .unwrap_or_default()
    });
    SHOWN.with(|shown| *shown.borrow_mut() = (profile, choices));
    entries
}

fn shown(command: u32) -> Option<(Option<String>, Choice)> {
    let index = command.checked_sub(FIRST_COMMAND)? as usize;
    SHOWN.with(|shown| {
        let shown = shown.borrow();
        shown
            .1
            .get(index)
            .cloned()
            .map(|choice| (shown.0.clone(), choice))
    })
}

/// Which manifest shortcuts take effect. The browser's own always win, then
/// whichever extension came first, as Chrome leaves a clash unbound.
fn free_shortcuts<'a>(
    extensions: impl Iterator<Item = (&'a str, &'a [Command])>,
    is_taken: impl Fn(&Keystroke) -> bool,
) -> Vec<(Keystroke, String, Command)> {
    let mut bound: Vec<(Keystroke, String, Command)> = Vec::new();
    for (extension, commands) in extensions {
        for command in commands {
            let Some(keystroke) = command
                .keystroke
                .as_deref()
                .and_then(|keys| Keystroke::parse(keys).ok())
            else {
                continue;
            };
            let clashes = bound
                .iter()
                .any(|(other, _, _)| same_keys(other, &keystroke));
            if !clashes && !is_taken(&keystroke) {
                bound.push((keystroke, extension.to_string(), command.clone()));
            }
        }
    }
    bound
}

fn same_keys(a: &Keystroke, b: &Keystroke) -> bool {
    a.modifiers == b.modifiers && a.key == b.key
}

impl Hub {
    /// Catches extension shortcuts wherever the keyboard is. A page takes
    /// keys for itself, so they are also reserved from pages, which hand
    /// them to this: see `refresh_shortcuts`.
    pub(super) fn listen_for_shortcuts(&mut self, cx: &mut Context<Self>) {
        let hub = cx.weak_entity();
        let interceptor = cx.intercept_keystrokes(move |event, _, cx| {
            let Some(hub) = hub.upgrade() else { return };
            let found = hub
                .read(cx)
                .shortcuts
                .iter()
                .find(|(keystroke, _, _)| same_keys(keystroke, &event.keystroke))
                .map(|(_, extension, command)| (extension.clone(), command.clone()));
            let Some((extension, command)) = found else {
                return;
            };
            cx.stop_propagation();
            cx.defer(move |cx| {
                hub.update(cx, |hub, cx| hub.run_command(&extension, &command, cx));
            });
        });
        self._observers.push(interceptor);
    }

    /// Works out the shortcuts anew, for when the extensions change.
    pub(super) fn refresh_shortcuts(&mut self, cx: &mut Context<Self>) {
        let extensions = self
            .extensions
            .iter()
            .map(|extension| (extension.id.as_str(), extension.info.commands.as_slice()));
        self.shortcuts = free_shortcuts(extensions, crate::actions::is_browser_shortcut);
        let keys: Vec<String> = self
            .shortcuts
            .iter()
            .filter_map(|(_, _, command)| command.keystroke.clone())
            .collect();
        if let Some(engine) = cx.try_global::<crate::Engine>() {
            engine.0.reserve_shortcuts(&keys);
        }
    }

    /// The user pressed a shortcut, which counts as pressing the extension.
    fn run_command(&mut self, extension: &str, command: &Command, cx: &mut Context<Self>) {
        // A first run's welcome page is no page of the browser's yet: its
        // shortcuts, like its own, wait until it is done.
        if self.first_run_in_front(cx) {
            return;
        }
        if command.opens_action() {
            let anchor = self.default_anchor(cx);
            self.press(extension, anchor, cx);
            return;
        }
        self.grant_active_tab(extension, cx);
        let tab = self.active_tab_for(extension, cx);
        self.send_event(
            extension,
            "commands.onCommand",
            json!([command.name, tab]),
            cx,
        );
    }

    fn on_menu_chosen(
        &mut self,
        profile: Option<String>,
        choice: Choice,
        target: &ContextTarget,
        cx: &mut App,
    ) {
        let own = self.menu_profile();
        if profile != own || self.extension(&choice.extension).is_none() {
            return;
        }
        let Some(info) = update_menus(own, |menus| menus.choose(&choice, target)) else {
            return;
        };
        self.grant_active_tab(&choice.extension, cx);
        let tab: Value = self.active_tab_for(&choice.extension, cx);
        self.send_event(
            &choice.extension,
            "contextMenus.onClicked",
            json!([info, tab]),
            cx,
        );
    }
}

impl BrowserWindow {
    /// Passes on a chosen right-click row if it is an extension's, and says
    /// whether it was.
    pub(in crate::browser) fn on_extension_menu_command(
        &mut self,
        command: u32,
        target: &ContextTarget,
        cx: &mut Context<Self>,
    ) -> bool {
        if self.is_private() || self.is_agent() {
            return false;
        }
        let Some((profile, choice)) = shown(command) else {
            return false;
        };
        if let Some(hub) = self.space_hub(cx) {
            let target = target.clone();
            // After this update: the hub reaches back into this window.
            cx.defer(move |cx| {
                hub.update(cx, |hub, cx| {
                    hub.on_menu_chosen(profile, choice, &target, cx)
                });
            });
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn command(name: &str, keys: &str) -> Command {
        Command {
            name: name.into(),
            keystroke: Some(keys.into()),
        }
    }

    #[test]
    fn the_first_extension_keeps_a_shortcut_two_want() {
        let (a, b) = (
            vec![command("one", "cmd-shift-y")],
            vec![
                command("two", "shift-cmd-y"),
                command("three", "alt-shift-m"),
            ],
        );
        let bound = free_shortcuts(
            [("a", a.as_slice()), ("b", b.as_slice())].into_iter(),
            |_| false,
        );
        let names: Vec<_> = bound
            .iter()
            .map(|(_, extension, command)| (extension.as_str(), command.name.as_str()))
            .collect();
        assert_eq!(names, [("a", "one"), ("b", "three")]);
    }

    #[test]
    fn an_extension_never_gets_a_shortcut_of_the_browsers() {
        let commands = vec![command("tab", "cmd-t"), command("own", "cmd-shift-y")];
        let reserved = Keystroke::parse("cmd-t").unwrap();
        let bound = free_shortcuts([("a", commands.as_slice())].into_iter(), |keys| {
            same_keys(keys, &reserved)
        });
        assert_eq!(bound.len(), 1);
        assert_eq!(bound[0].2.name, "own");
    }

    #[test]
    fn a_number_from_a_menu_finds_its_item_or_nothing() {
        SHOWN.with(|shown| {
            *shown.borrow_mut() = (None, Vec::new());
        });
        assert_eq!(shown(FIRST_COMMAND), None);
        assert_eq!(shown(5), None);
    }

    #[test]
    fn context_menus_stay_isolated_per_profile() {
        MENUS.with(|menus| menus.borrow_mut().clear());
        update_menus(None, |menus| {
            menus
                .create(
                    "ext-main",
                    "Main Ext",
                    &json!({ "id": "m1", "title": "Main Item" }),
                )
                .unwrap();
        });
        update_menus(Some("profile-work".into()), |menus| {
            menus
                .create(
                    "ext-work",
                    "Work Ext",
                    &json!({ "id": "w1", "title": "Work Item" }),
                )
                .unwrap();
        });
        let main_target = ContextTarget {
            page_url: "https://example.com/".into(),
            ..Default::default()
        };
        let work_target = ContextTarget {
            page_url: "https://example.com/".into(),
            profile: Some("profile-work".into()),
            ..Default::default()
        };
        let other_target = ContextTarget {
            page_url: "https://example.com/".into(),
            profile: Some("profile-personal".into()),
            ..Default::default()
        };
        let main_entries = context_menu_items(&main_target);
        assert_eq!(main_entries.len(), 1);
        assert_eq!(shown(FIRST_COMMAND).unwrap().0, None);
        let work_entries = context_menu_items(&work_target);
        assert_eq!(work_entries.len(), 1);
        assert_eq!(
            shown(FIRST_COMMAND).unwrap().0.as_deref(),
            Some("profile-work")
        );
        assert!(context_menu_items(&other_target).is_empty());
        MENUS.with(|menus| menus.borrow_mut().clear());
    }
}

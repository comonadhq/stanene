//! Moving in from another browser, as the onboarding page asks: reading what
//! was picked, adding it to the sidebar, then the history and the extensions.
//! Reading and planning are in `crate::browser_import`, and nothing is
//! written until the page says go. The sidebar is saved in one step, and
//! undone in memory if that fails. History and extensions come after, and a
//! failure in either costs nothing else.
//!
//! Safari comes another way, from the file it exports, but what is in it
//! lands the same: bookmarks in one pinned folder, history in the store.
//!
//! Bookmarks become pinned tabs, which have no webview until they are opened,
//! so a few thousand of them cost only their rows.

use std::{
    path::PathBuf,
    sync::atomic::{AtomicBool, Ordering},
};

use gpui::{Context, Task};
use serde_json::{json, Value};

use super::{folders::Folder, profile_key, BrowserWindow, Space, Tab};
use crate::{
    browser_import::{
        self, bookmarks, history,
        plan::{self, Existing, ExistingFolder, ExistingSpace, FolderRef, Plan},
        profile_folder, safari, Choice, Read,
    },
    prefs,
    style::theme_presets,
};

/// How many warnings the page gets. Arc's sidebar alone can have hundreds.
const MAX_WARNINGS: usize = 40;

/// What an import added, to take back if it could not be saved.
#[derive(Default)]
struct Added {
    spaces: Vec<u64>,
    tabs: Vec<u64>,
    folders: Vec<(u64, u64)>,
}

/// Whether an import from another browser is under way: see `run_import`.
static IMPORTING: AtomicBool = AtomicBool::new(false);

impl Space {
    fn existing(&self) -> ExistingSpace {
        ExistingSpace {
            name: self.name.clone(),
            profile: self.profile.clone(),
            pins: self
                .tabs
                .iter()
                .filter(|tab| tab.pinned)
                .map(|tab| tab.url.clone())
                .collect(),
            folders: self
                .folders
                .iter()
                .map(|folder| ExistingFolder {
                    id: folder.id,
                    parent: folder.parent,
                    name: folder.name.clone(),
                })
                .collect(),
        }
    }
}

/// What the page is told when it is done.
#[derive(Default)]
struct Done {
    bookmarks: usize,
    favorites: usize,
    spaces: usize,
    history: usize,
    extensions: usize,
    warnings: Vec<String>,
}

impl Done {
    fn into_json(mut self) -> Value {
        if self.warnings.len() > MAX_WARNINGS {
            let more = self.warnings.len() - (MAX_WARNINGS - 1);
            self.warnings.truncate(MAX_WARNINGS - 1);
            self.warnings
                .push(format!("And {more} more things that stay behind."));
        }
        json!({
            "bookmarks": self.bookmarks,
            "favorites": self.favorites,
            "history": self.history,
            "extensions": self.extensions,
            "spaces": self.spaces,
            "warnings": self.warnings,
        })
    }
}

#[derive(Default)]
struct SavedImportCounts {
    spaces: usize,
    pins: usize,
    favorites: usize,
}

impl BrowserWindow {
    /// What importing has to keep clear of.
    fn import_existing(&self) -> Existing {
        Existing {
            spaces: self.spaces.iter().map(Space::existing).collect(),
            current: self.current,
            favorites: self
                .spaces
                .iter()
                .flat_map(|space| &space.favorites)
                .map(|tab| (tab.url.clone(), tab.profile.clone()))
                .collect(),
        }
    }

    /// Adds a plan to the spaces, in memory, and notes what it added.
    fn apply_import(&mut self, plan: &Plan) -> Added {
        let mut added = Added::default();
        let shown = self.current;
        let presets = theme_presets();
        for space in &plan.spaces {
            let index = match space.target {
                Some(index) => index,
                None => {
                    let theme = presets
                        .iter()
                        .find(|preset| self.spaces.iter().all(|space| space.theme != **preset))
                        .unwrap_or(&presets[self.spaces.len() % presets.len()])
                        .clone();
                    let id = crate::prefs::new_space_id();
                    self.spaces.push(Space {
                        id,
                        name: space.name.clone(),
                        icon: space.icon.clone(),
                        theme,
                        tabs: Vec::new(),
                        favorites: Vec::new(),
                        last_active: None,
                        pins_collapsed: false,
                        folders: Vec::new(),
                        profile: space.profile.clone(),
                    });
                    added.spaces.push(id);
                    self.spaces.len() - 1
                }
            };
            // `add_tab` and `settle_pins` work on the space showing.
            self.current = index;
            let space_id = self.spaces[index].id;
            let mut ids = Vec::new();
            let folder_id = |ids: &[u64], folder: FolderRef| match folder {
                FolderRef::Existing(id) => id,
                FolderRef::New(at) => ids[at],
            };
            for folder in &space.folders {
                let id = self.next_folder_id();
                let parent = folder.parent.map(|parent| folder_id(&ids, parent));
                ids.push(id);
                self.spaces[index].folders.push(Folder {
                    id,
                    parent,
                    name: folder.name.clone(),
                    collapsed: folder.collapsed,
                });
                added.folders.push((space_id, id));
            }
            for pin in &space.pins {
                let id = self.add_tab(pin.url.clone(), pin.title.clone(), "world", true);
                added.tabs.push(id);
                if let Some(tab) = self.tab_mut(id) {
                    tab.folder = pin.folder.map(|folder| folder_id(&ids, folder));
                }
            }
            self.settle_pins();
        }
        self.current = shown;
        for favorite in &plan.favorites {
            let id = self.next_tab_id();
            let home = self.favorite_home(favorite.profile.as_deref());
            self.spaces[home].favorites.push(Tab {
                profile: favorite.profile.clone(),
                ..Tab::unloaded(id, favorite.url.clone(), favorite.title.clone(), true)
            });
            added.tabs.push(id);
        }
        added
    }

    /// Takes an import back out, to the state it found.
    fn undo_import(&mut self, added: Added) {
        self.spaces
            .retain(|space| !added.spaces.contains(&space.id));
        self.current = self.current.min(self.spaces.len().saturating_sub(1));
        for space in &mut self.spaces {
            space.tabs.retain(|tab| !added.tabs.contains(&tab.id));
            space.favorites.retain(|tab| !added.tabs.contains(&tab.id));
            space
                .folders
                .retain(|folder| !added.folders.contains(&(space.id, folder.id)));
        }
    }

    /// Why this window can't take an import, if it can't. A private window
    /// has none of the saved spaces, and an agent's has only its own, so
    /// saving either one's sidebar would replace the person's spaces with
    /// what little it has.
    pub(super) fn refuses_import(&self) -> Option<&'static str> {
        if self.is_private() {
            Some("Import from a normal window, not a private one.")
        } else if self.is_agent() {
            Some("Import from one of your own windows, not an agent's.")
        } else {
            None
        }
    }

    /// Plans what was read against what is here right now, adds it to the
    /// sidebar and saves it, or leaves everything as it was if saving fails.
    /// The plan comes back for the profiles it put Arc's spaces in.
    fn add_read(
        &mut self,
        read: &Read,
        done: &mut Done,
        cx: &mut Context<Self>,
    ) -> Result<Plan, String> {
        // Asked again here, where the spaces are written: this saves them
        // without `save_spaces`, which would have said no.
        if let Some(why) = self.refuses_import() {
            return Err(why.to_string());
        }
        let existing = self.import_existing();
        let mut plan = Plan::default();
        plan::plan_bookmarks(&read.bookmarks, &existing, &mut plan);
        if let Some(sidebar) = &read.arc {
            plan::plan_arc(sidebar, &read.arc_names, &existing, &mut plan);
        }
        let added = self.apply_import(&plan);
        if let Err(error) = self.write_spaces(cx) {
            self.undo_import(added);
            log::warn!("could not save the import: {error}");
            return Err("Couldn't save, so nothing changed.".to_string());
        }
        cx.notify();
        done.bookmarks = plan.pins();
        done.spaces = plan.new_spaces();
        done.warnings.append(&mut plan.warnings);
        Ok(plan)
    }

    /// Imports what the user picked on the onboarding page. Bookmarks and
    /// Arc's sidebar first, saved at once; then history and extensions, which
    /// take longer. The task ends with what the page is told when done, or
    /// with why nothing could be done at all.
    pub(super) fn run_import(
        &mut self,
        choice: Choice,
        cx: &mut Context<Self>,
    ) -> Task<Result<Value, String>> {
        if let Some(why) = self.refuses_import() {
            return Task::ready(Err(why.into()));
        }
        // One at a time, whichever page asked: a second, started from a
        // welcome page opened again, would plan against a sidebar the first
        // is still adding to.
        if IMPORTING.swap(true, Ordering::SeqCst) {
            return Task::ready(Err("An import is already under way.".into()));
        }
        let task = self.import_chosen(choice, cx);
        cx.spawn(async move |_, _| {
            let result = task.await;
            IMPORTING.store(false, Ordering::SeqCst);
            result
        })
    }

    fn import_chosen(
        &mut self,
        choice: Choice,
        cx: &mut Context<Self>,
    ) -> Task<Result<Value, String>> {
        cx.spawn(async move |this, cx| {
            let wants_extensions = choice.extensions;
            let read = cx
                .background_executor()
                .spawn(async move {
                    let sources = browser_import::scan();
                    browser_import::read_chosen(&sources, &choice)
                })
                .await;
            let mut done = Done {
                warnings: read.warnings.clone(),
                ..Done::default()
            };

            // The sidebar, planned against what is here right now.
            let history_sources = this
                .update(cx, |this, cx| {
                    let plan = this.add_read(&read, &mut done, cx)?;
                    // History goes to the profile its pages were saved in:
                    // the space showing for bookmarks, the planned profile
                    // for each of Arc's.
                    let here = this.space().profile.clone();
                    let sources: Vec<history::Source> = read
                        .history
                        .iter()
                        .map(|from| {
                            let profile = match &from.arc {
                                Some(arc) => plan.arc_profiles.get(arc).cloned().flatten(),
                                None => here.clone(),
                            };
                            history::Source {
                                profile: profile_key(profile.as_deref()),
                                dir: from.dir.clone(),
                                label: from.label.clone(),
                                firefox: from.firefox,
                            }
                        })
                        .collect();
                    Ok::<_, String>(sources)
                })
                .map_err(|_| "The window closed.".to_string())??;

            if !history_sources.is_empty() {
                cx.update(|cx| super::pages::post_import_step("import", "Bringing over your history…", cx));
                let outcome = cx
                    .background_executor()
                    .spawn(async move { history::import(&history_sources) })
                    .await;
                done.history = outcome.visits;
                if !outcome.failed.is_empty() {
                    done.warnings.push(format!(
                        "The history from {} couldn't be read. Quit it and import again: nothing gets doubled.",
                        outcome.failed.join(", ")
                    ));
                }
                // The command bar picks it up the next time it looks.
            }

            if wants_extensions && !read.extensions.is_empty() {
                let ids = read.extensions.clone();
                // Not counted: those already here are left out further on.
                cx.update(|cx| super::pages::post_import_step("import", "Adding your extensions…", cx));
                match cx.update(|cx| super::extensions::import_from_store(ids, cx)) {
                    Some(task) => {
                        let (count, failed) = task.await;
                        done.extensions = count;
                        done.warnings.extend(failed);
                    }
                    None => done.warnings.push(
                        "Extensions couldn't be added yet. Try again in a moment.".into(),
                    ),
                }
            }
            Ok(done.into_json())
        })
    }

    /// Imports the .zip Safari exported: its bookmarks into one pinned
    /// folder in the space showing, saved at once, then its history into that
    /// space's profile. The task ends with what the page is told when done,
    /// or with why nothing could be done at all.
    pub(super) fn run_safari_import(
        &mut self,
        zip: PathBuf,
        cx: &mut Context<Self>,
    ) -> Task<Result<Value, String>> {
        if let Some(why) = self.refuses_import() {
            return Task::ready(Err(why.into()));
        }
        let saves_passwords = gpui_cef::saves_passwords();
        cx.spawn(async move |this, cx| {
            let export = cx
                .background_executor()
                .spawn(async move { safari::read_export(&zip, saves_passwords) })
                .await?;
            let mut done = Done {
                warnings: export.warnings,
                ..Done::default()
            };
            let mut read = Read::default();
            if !export.bookmarks.items.is_empty() {
                read.bookmarks.push((
                    bookmarks::folder_name(browser_import::SAFARI.name),
                    export.bookmarks.items,
                ));
            }
            done.warnings.extend(export.bookmarks.warnings);
            let profile = this
                .update(cx, |this, cx| {
                    this.add_read(&read, &mut done, cx)?;
                    Ok::<_, String>(profile_key(this.space().profile.as_deref()))
                })
                .map_err(|_| "The window closed.".to_string())??;

            let pages = export.history;
            if !pages.is_empty() {
                cx.update(|cx| super::pages::post_import_step("safari", "Bringing over your history…", cx));
                let imported = cx
                    .background_executor()
                    .spawn(async move { history::import_visited(&profile, &pages) })
                    .await;
                match imported {
                    Ok(visits) => done.history = visits,
                    Err(error) => {
                        log::warn!("could not import Safari's history: {error}");
                        done.warnings.push(
                            "Safari's history couldn't be saved. Import the file again: nothing gets doubled."
                                .into(),
                        );
                    }
                }
            }
            let mut reply = done.into_json();
            // Safari's passwords are only ever pointed to, never read.
            reply["passwords"] = 0.into();
            Ok(reply)
        })
    }

    fn apply_saved_profile_import(
        &mut self,
        spaces: Vec<prefs::SavedSpace>,
        favorites: Vec<prefs::SavedPin>,
        cx: &mut Context<Self>,
    ) -> Result<SavedImportCounts, String> {
        if let Some(why) = self.refuses_import() {
            return Err(why.to_string());
        }
        let mut added = Added::default();
        let mut prev_icons: Vec<(usize, String)> = Vec::new();
        let mut counts = SavedImportCounts::default();
        let showing = self.current;

        for saved in spaces {
            let found = self.spaces.iter().position(|space| {
                profile_folder::space_matches_saved(
                    &space.name,
                    space.profile.as_deref(),
                    &saved.name,
                    saved.profile.as_deref(),
                )
            });
            let index = match found {
                Some(index) => {
                    if self.spaces[index].icon.is_empty() && !saved.icon.is_empty() {
                        prev_icons.push((index, std::mem::take(&mut self.spaces[index].icon)));
                        self.spaces[index].icon = saved.icon;
                    }
                    index
                }
                None => {
                    let id = prefs::new_space_id();
                    self.spaces.push(Space {
                        id,
                        name: saved.name,
                        icon: saved.icon,
                        theme: saved.theme,
                        tabs: Vec::new(),
                        favorites: Vec::new(),
                        last_active: None,
                        pins_collapsed: saved.pins_collapsed,
                        folders: Vec::new(),
                        profile: saved.profile,
                    });
                    added.spaces.push(id);
                    counts.spaces += 1;
                    self.spaces.len() - 1
                }
            };
            self.current = index;
            let space_id = self.spaces[index].id;
            let existing_folders: Vec<u64> = self.spaces[index]
                .folders
                .iter()
                .map(|folder| folder.id)
                .collect();
            let folders = self.merge_imported_folders(&saved.folders);
            for folder in &self.spaces[index].folders {
                if !existing_folders.contains(&folder.id) {
                    added.folders.push((space_id, folder.id));
                }
            }
            for pin in saved.pins {
                if profile_folder::has_pinned_url(
                    self.tabs().iter().map(|tab| (tab.pinned, tab.url.as_str())),
                    &pin.url,
                ) {
                    continue;
                }
                let folder = pin.folder.and_then(|id| folders.get(&id).copied());
                let id = self.add_tab(pin.url, pin.title, "world", true);
                if let Some(tab) = self.tab_mut(id) {
                    tab.folder = folder;
                    tab.name = pin.name;
                }
                added.tabs.push(id);
                counts.pins += 1;
            }
            self.settle_pins();
            for pin in saved.favorites {
                if self.space().favorites.iter().any(|tab| tab.url == pin.url) {
                    continue;
                }
                let id = self.add_tab(pin.url, pin.title, "world", true);
                if let Some(tab) = self.tab_mut(id) {
                    if pin.profile.is_some() {
                        tab.profile = pin.profile;
                    }
                    tab.name = pin.name;
                }
                self.move_to_favorites(id, usize::MAX, cx);
                added.tabs.push(id);
                counts.favorites += 1;
            }
        }
        for pin in favorites {
            self.current = self.favorite_home(pin.profile.as_deref());
            if self.space().favorites.iter().any(|tab| tab.url == pin.url) {
                continue;
            }
            let id = self.add_tab(pin.url, pin.title, "world", true);
            if let Some(tab) = self.tab_mut(id) {
                if pin.profile.is_some() {
                    tab.profile = pin.profile;
                }
                tab.name = pin.name;
            }
            self.move_to_favorites(id, usize::MAX, cx);
            added.tabs.push(id);
            counts.favorites += 1;
        }
        self.current = showing;

        if let Err(error) = self.write_spaces(cx) {
            self.undo_import(added);
            for (index, icon) in prev_icons {
                if let Some(space) = self.spaces.get_mut(index) {
                    space.icon = icon;
                }
            }
            log::warn!("could not save the profile folder import: {error}");
            return Err("Couldn't save, so nothing changed.".to_string());
        }
        cx.notify();
        Ok(counts)
    }

    pub(super) fn run_profile_folder_import(
        &mut self,
        dir: PathBuf,
        page: &'static str,
        field: &'static str,
        cx: &mut Context<Self>,
    ) -> Task<Result<Value, String>> {
        if let Some(why) = self.refuses_import() {
            return Task::ready(Err(why.into()));
        }
        if IMPORTING.swap(true, Ordering::SeqCst) {
            return Task::ready(Err("An import is already under way.".into()));
        }
        let task = self.import_profile_folder(dir, page, field, cx);
        cx.spawn(async move |_, _| {
            let result = task.await;
            IMPORTING.store(false, Ordering::SeqCst);
            result
        })
    }

    fn import_profile_folder(
        &mut self,
        dir: PathBuf,
        page: &'static str,
        field: &'static str,
        cx: &mut Context<Self>,
    ) -> Task<Result<Value, String>> {
        cx.spawn(async move |this, cx| {
            let current_profile = prefs::profile_dir();
            let found = cx
                .background_executor()
                .spawn(async move { profile_folder::read_folder(&dir, current_profile.as_deref()) })
                .await?;
            let mut done = Done {
                warnings: found.warnings,
                ..Done::default()
            };
            let counts = this
                .update(cx, |this, cx| {
                    this.apply_saved_profile_import(found.spaces, found.favorites, cx)
                })
                .map_err(|_| "The window closed.".to_string())??;
            done.spaces = counts.spaces;
            done.bookmarks = counts.pins;
            done.favorites = counts.favorites;

            let history_sources = found.history_sources;
            let imported_db = found.imported_history_db;
            if !history_sources.is_empty() || imported_db.is_some() {
                cx.update(|cx| {
                    super::pages::post_import_step_on(
                        page,
                        field,
                        "Bringing over your history…",
                        cx,
                    )
                });
                let (visits, failed) = cx
                    .background_executor()
                    .spawn(async move {
                        let mut total = 0;
                        let mut failed = Vec::new();
                        if !history_sources.is_empty() {
                            let outcome = history::import(&history_sources);
                            total += outcome.visits;
                            failed.extend(outcome.failed);
                        }
                        if let Some(db) = imported_db {
                            match history::import_store_file(&db) {
                                Ok(count) => total += count,
                                Err(error) => {
                                    log::warn!("could not import carried history: {error}");
                                    failed.push("imported history".into());
                                }
                            }
                        }
                        (total, failed)
                    })
                    .await;
                done.history = visits;
                if !failed.is_empty() {
                    done.warnings.push(format!(
                        "The history from {} couldn't be read. Quit the other browser and import again: nothing gets doubled.",
                        failed.join(", ")
                    ));
                }
                if visits > 0 {
                    cx.update(|cx| {
                        crate::history::History::global(cx)
                            .update(cx, |history, cx| history.reload(cx));
                    });
                }
            }
            Ok(done.into_json())
        })
    }
}

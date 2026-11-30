use std::{
    fs,
    path::{Path, PathBuf},
};

use serde_json::Value;

use super::{history, MAX_FILE};
use crate::{
    browser::profiles,
    prefs::{self, SavedFolder, SavedPin, SavedSpace},
};

const MAX_SPACES: usize = 64;
const MAX_PINS: usize = 1000;
const MAX_FOLDERS: usize = 256;
const MAX_NAME: usize = 64;
const MAX_TITLE: usize = 300;
const MAX_URL: usize = 2048;

#[derive(Default)]
pub struct ProfileFolderImport {
    pub spaces: Vec<SavedSpace>,
    pub favorites: Vec<SavedPin>,
    pub history_sources: Vec<history::Source>,
    pub imported_history_db: Option<PathBuf>,
    pub warnings: Vec<String>,
}

fn clipped(text: &str, limit: usize) -> String {
    text.chars().take(limit).collect()
}

fn is_web_url(url: &str) -> bool {
    url.len() <= MAX_URL && (url.starts_with("https://") || url.starts_with("http://"))
}

const MAX_PROFILE_FOLDER_BYTES: usize = 240;

fn sanitize_profile(profile: Option<String>) -> Option<String> {
    let raw = profile?;
    let trimmed = raw.trim();
    if trimmed.is_empty()
        || trimmed == profiles::AGENTS
        || trimmed == profiles::AGENTS_FOLDER
        || trimmed.chars().any(char::is_control)
        || profiles::folder_name(trimmed).len() > MAX_PROFILE_FOLDER_BYTES
    {
        return None;
    }
    Some(trimmed.to_string())
}

fn sanitize_pins(pins: Vec<SavedPin>) -> Vec<SavedPin> {
    pins.into_iter()
        .filter(|pin| is_web_url(&pin.url))
        .take(MAX_PINS)
        .map(|pin| SavedPin {
            name: pin.name.map(|name| clipped(&name, MAX_TITLE)),
            title: clipped(&pin.title, MAX_TITLE),
            profile: sanitize_profile(pin.profile),
            ..pin
        })
        .collect()
}

fn sanitize_folders(folders: Vec<SavedFolder>) -> Vec<SavedFolder> {
    folders
        .into_iter()
        .take(MAX_FOLDERS)
        .map(|folder| SavedFolder {
            name: clipped(&folder.name, MAX_NAME),
            ..folder
        })
        .collect()
}

fn is_regular_file(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|meta| meta.file_type().is_file())
}

fn is_real_dir(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|meta| meta.file_type().is_dir())
}

fn read_preferences(
    dir: &Path,
    warnings: &mut Vec<String>,
) -> Option<(Vec<SavedSpace>, Vec<SavedPin>)> {
    let path = dir.join("ui-preferences.json");
    let meta = fs::symlink_metadata(&path).ok()?;
    if !meta.file_type().is_file() {
        warnings.push("Skipped ui-preferences.json because it is not a regular file.".into());
        return None;
    }
    if meta.len() > MAX_FILE {
        warnings.push("Skipped ui-preferences.json because it is too large.".into());
        return None;
    }
    let text = match fs::read_to_string(&path) {
        Ok(text) => text,
        Err(error) => {
            warnings.push(format!("Could not read ui-preferences.json: {error}"));
            return None;
        }
    };
    let Ok(Value::Object(map)) = serde_json::from_str::<Value>(&text) else {
        warnings.push("Could not parse ui-preferences.json.".into());
        return None;
    };
    let has_sidebar = map.contains_key("spaces")
        || map.contains_key("pinned_tabs")
        || map.contains_key("favorites");
    if !has_sidebar {
        return Some((Vec::new(), Vec::new()));
    }
    let (raw_spaces, raw_favorites) = prefs::parse_spaces_without_icons(&map);
    let spaces = raw_spaces
        .into_iter()
        .take(MAX_SPACES)
        .map(|space| SavedSpace {
            name: clipped(&space.name, MAX_NAME),
            icon: clipped(&space.icon, MAX_NAME),
            pins: sanitize_pins(space.pins),
            favorites: sanitize_pins(space.favorites),
            folders: sanitize_folders(space.folders),
            profile: sanitize_profile(space.profile),
            ..space
        })
        .collect();
    Some((spaces, sanitize_pins(raw_favorites)))
}

fn discover_history_sources(dir: &Path) -> Vec<history::Source> {
    let mut sources = Vec::new();
    let default_dir = dir.join("Default");
    if is_real_dir(&default_dir) && is_regular_file(&default_dir.join("History")) {
        sources.push(history::Source {
            profile: crate::extensions::MAIN_PROFILE.to_string(),
            dir: default_dir,
            label: "Main profile".into(),
            firefox: false,
        });
    }
    let Ok(entries) = fs::read_dir(dir) else {
        return sources;
    };
    let mut extra: Vec<(String, PathBuf)> = entries
        .filter_map(Result::ok)
        .filter_map(|entry| {
            let name = entry.file_name().to_str()?.to_string();
            if !name.starts_with("profile-") || name == profiles::AGENTS_FOLDER {
                return None;
            }
            let path = entry.path();
            (is_real_dir(&path) && is_regular_file(&path.join("History"))).then_some((name, path))
        })
        .collect();
    extra.sort_by(|a, b| a.0.cmp(&b.0));
    for (name, path) in extra {
        sources.push(history::Source {
            profile: name.clone(),
            dir: path,
            label: name,
            firefox: false,
        });
    }
    sources
}

pub fn space_matches_saved(
    existing_name: &str,
    existing_profile: Option<&str>,
    saved_name: &str,
    saved_profile: Option<&str>,
) -> bool {
    existing_name == saved_name && profiles::same(existing_profile, saved_profile)
}

pub fn has_pinned_url<'a>(tabs: impl IntoIterator<Item = (bool, &'a str)>, url: &str) -> bool {
    tabs.into_iter()
        .any(|(pinned, tab_url)| pinned && tab_url == url)
}

pub fn read_folder(
    dir: &Path,
    current_profile: Option<&Path>,
) -> Result<ProfileFolderImport, String> {
    if !dir.is_dir() {
        return Err("Choose a folder.".into());
    }
    if let (Ok(chosen), Some(Ok(active))) =
        (fs::canonicalize(dir), current_profile.map(fs::canonicalize))
    {
        if chosen == active {
            return Err("That is already your current profile folder.".into());
        }
    }

    let mut result = ProfileFolderImport::default();
    let has_prefs = match read_preferences(dir, &mut result.warnings) {
        Some((spaces, favorites)) => {
            result.spaces = spaces;
            result.favorites = favorites;
            true
        }
        None => false,
    };
    result.history_sources = discover_history_sources(dir);
    let imported_db = dir.join("Imported History.sqlite");
    if is_regular_file(&imported_db) {
        result.imported_history_db = Some(imported_db);
    }

    if !has_prefs && result.history_sources.is_empty() && result.imported_history_db.is_none() {
        return Err("That folder does not look like a browser profile folder.".into());
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::symlink;

    use rusqlite::{params, Connection};
    use serde_json::json;

    use super::*;

    fn scratch(label: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "stanene-profile-folder-{label}-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn write_chromium_history(dir: &Path, url: &str, title: &str) {
        fs::create_dir_all(dir).unwrap();
        let conn = Connection::open(dir.join("History")).unwrap();
        conn.execute_batch(
            "CREATE TABLE urls (
                id INTEGER PRIMARY KEY,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                visit_count INTEGER NOT NULL,
                typed_count INTEGER NOT NULL,
                last_visit_time INTEGER NOT NULL,
                hidden INTEGER NOT NULL
            );
            CREATE TABLE visits (
                id INTEGER PRIMARY KEY,
                url INTEGER NOT NULL,
                visit_time INTEGER NOT NULL,
                transition INTEGER NOT NULL
            );",
        )
        .unwrap();
        let chromium_ts: i64 = (1_700_000_000_000 + 11_644_473_600_000) * 1000;
        conn.execute(
            "INSERT INTO urls (id, url, title, visit_count, typed_count, last_visit_time, hidden)
             VALUES (1, ?1, ?2, 3, 1, ?3, 0)",
            params![url, title, chromium_ts],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO visits (id, url, visit_time, transition) VALUES (1, 1, ?1, 0)",
            params![chromium_ts],
        )
        .unwrap();
    }

    fn write_imported_history_db(path: &Path) {
        let conn = Connection::open(path).unwrap();
        conn.execute_batch(
            "CREATE TABLE pages (
                id INTEGER PRIMARY KEY,
                profile TEXT NOT NULL,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                visit_count INTEGER NOT NULL,
                typed_count INTEGER NOT NULL,
                last_visit INTEGER NOT NULL,
                UNIQUE (profile, url)
            );
            CREATE TABLE visits (
                page INTEGER NOT NULL REFERENCES pages (id),
                visited_at INTEGER NOT NULL,
                transition INTEGER NOT NULL,
                PRIMARY KEY (page, visited_at)
            ) WITHOUT ROWID;",
        )
        .unwrap();
        conn.execute(
            "INSERT INTO pages (id, profile, url, title, visit_count, typed_count, last_visit)
             VALUES (1, '', 'https://archive.example/', 'Archive', 2, 1, 1700000001000),
                    (2, 'agents-profile', 'https://secret.example/', 'Agent', 1, 0, 1700000002000),
                    (3, '', 'file:///etc/passwd', 'File', 1, 0, 1700000003000)",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO visits (page, visited_at, transition)
             VALUES (1, 1700000001000, 0), (2, 1700000002000, 0), (3, 1700000003000, 0)",
            [],
        )
        .unwrap();
    }

    #[test]
    fn reads_spaces_favorites_pins_folders_and_all_history_sources() {
        let dir = scratch("full");
        let prefs = json!({
            "spaces": [
                {
                    "id": 1,
                    "name": "Personal",
                    "icon": "home",
                    "pinned_tabs": [
                        { "url": "https://pin.example/", "title": "Pin", "folder": 10 }
                    ],
                    "favorites": [
                        { "url": "https://fav.example/", "title": "Fav" }
                    ],
                    "folders": [
                        { "id": 10, "parent": null, "name": "Reading", "collapsed": false }
                    ]
                },
                {
                    "id": 2,
                    "name": "Work",
                    "icon": "briefcase",
                    "profile": "Work",
                    "pinned_tabs": [
                        { "url": "https://work.example/", "title": "Work" }
                    ],
                    "favorites": [
                        { "url": "https://mail.example/", "title": "Mail", "profile": "Work" }
                    ]
                }
            ]
        });
        fs::write(dir.join("ui-preferences.json"), prefs.to_string()).unwrap();
        write_chromium_history(&dir.join("Default"), "https://main.example/", "Main");
        write_chromium_history(&dir.join("profile-work"), "https://work.example/", "Work");
        write_chromium_history(
            &dir.join("agents-profile"),
            "https://agent.example/",
            "Agent",
        );
        write_imported_history_db(&dir.join("Imported History.sqlite"));

        let imported = read_folder(&dir, None).unwrap();
        assert_eq!(imported.spaces.len(), 2);
        assert_eq!(imported.spaces[0].name, "Personal");
        assert_eq!(imported.spaces[0].icon, "home");
        assert_eq!(imported.spaces[0].pins.len(), 1);
        assert_eq!(imported.spaces[0].favorites.len(), 1);
        assert_eq!(imported.spaces[0].folders.len(), 1);
        assert_eq!(imported.spaces[1].profile.as_deref(), Some("Work"));
        assert_eq!(imported.history_sources.len(), 2);
        assert_eq!(
            imported.history_sources[0].profile,
            crate::extensions::MAIN_PROFILE
        );
        assert_eq!(imported.history_sources[1].profile, "profile-work");
        assert!(imported.imported_history_db.is_some());

        let dest_store = dir.join("dest/Imported History.sqlite");
        let first = history::import_into(&imported.history_sources, &dest_store);
        assert_eq!(first.visits, 2);
        assert!(first.failed.is_empty());
        let carried = history::import_store_file_into(
            imported.imported_history_db.as_ref().unwrap(),
            &dest_store,
        )
        .unwrap();
        assert_eq!(carried, 1);
        let repeat = history::import_store_file_into(
            imported.imported_history_db.as_ref().unwrap(),
            &dest_store,
        )
        .unwrap();
        assert_eq!(repeat, 0);

        let main_hits =
            history::search_in(&dest_store, crate::extensions::MAIN_PROFILE, "example", 10)
                .unwrap();
        assert_eq!(main_hits.len(), 2);
        let work_hits = history::search_in(&dest_store, "profile-work", "work", 10).unwrap();
        assert_eq!(work_hits.len(), 1);
        let agent_hits = history::search_in(&dest_store, "agents-profile", "example", 10).unwrap();
        assert!(agent_hits.is_empty());

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn rejects_current_profile_and_unrelated_folders() {
        let dir = scratch("reject");
        assert!(read_folder(&dir, None).is_err());
        assert!(read_folder(&dir, Some(&dir)).is_err());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn sanitizes_non_web_urls_and_strips_agent_profile() {
        let dir = scratch("sanitize");
        let prefs = json!({
            "spaces": [{
                "name": "Test",
                "profile": profiles::AGENTS,
                "pinned_tabs": [
                    { "url": "javascript:alert(1)", "title": "Bad" },
                    { "url": "file:///etc/passwd", "title": "File" },
                    { "url": "https://safe.example/", "title": "Safe" }
                ],
                "favorites": [
                    { "url": "chrome://settings", "title": "Chrome" },
                    { "url": "https://fav.example/", "title": "Fav", "profile": "agents-profile" }
                ]
            }]
        });
        fs::write(dir.join("ui-preferences.json"), prefs.to_string()).unwrap();

        let imported = read_folder(&dir, None).unwrap();
        assert_eq!(imported.spaces[0].profile, None);
        assert_eq!(imported.spaces[0].pins.len(), 1);
        assert_eq!(imported.spaces[0].pins[0].url, "https://safe.example/");
        assert_eq!(imported.spaces[0].favorites.len(), 1);
        assert_eq!(imported.spaces[0].favorites[0].profile, None);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn ignores_symlinks_for_prefs_and_history() {
        let dir = scratch("symlinks");
        let outside = scratch("outside");
        fs::write(outside.join("ui-preferences.json"), r#"{"spaces":[]}"#).unwrap();
        write_chromium_history(&outside.join("Default"), "https://out.example/", "Out");
        symlink(
            outside.join("ui-preferences.json"),
            dir.join("ui-preferences.json"),
        )
        .unwrap();
        symlink(outside.join("Default"), dir.join("Default")).unwrap();

        assert!(read_folder(&dir, None).is_err());
        let _ = fs::remove_dir_all(&dir);
        let _ = fs::remove_dir_all(&outside);
    }

    #[test]
    fn conflicting_profile_spaces_stay_separate_so_history_matches() {
        assert!(space_matches_saved("Personal", None, "Personal", None));
        assert!(space_matches_saved(
            "Work",
            Some("Work"),
            "Work",
            Some("work")
        ));
        assert!(!space_matches_saved(
            "Personal",
            None,
            "Personal",
            Some("Work")
        ));
        assert!(!space_matches_saved("Personal", None, "Work", None));
    }

    #[test]
    fn long_profile_names_keep_exact_folder_identity() {
        let dir = scratch("long-profile");
        let long_a = format!("{}alpha", "a".repeat(64));
        let long_b = format!("{}beta", "a".repeat(64));
        let folder_a = profiles::folder_name(&long_a);
        let folder_b = profiles::folder_name(&long_b);
        assert_ne!(folder_a, folder_b);

        let prefs = json!({
            "spaces": [
                { "name": "A", "profile": long_a },
                { "name": "B", "profile": long_b }
            ]
        });
        fs::write(dir.join("ui-preferences.json"), prefs.to_string()).unwrap();
        write_chromium_history(&dir.join(&folder_a), "https://a.example/", "A");
        write_chromium_history(&dir.join(&folder_b), "https://b.example/", "B");

        let imported = read_folder(&dir, None).unwrap();
        assert_eq!(imported.spaces[0].profile.as_deref(), Some(long_a.as_str()));
        assert_eq!(imported.spaces[1].profile.as_deref(), Some(long_b.as_str()));
        let imported_profiles: Vec<&str> = imported
            .history_sources
            .iter()
            .map(|src| src.profile.as_str())
            .collect();
        assert!(imported_profiles.contains(&folder_a.as_str()));
        assert!(imported_profiles.contains(&folder_b.as_str()));
        assert_eq!(
            profiles::folder_name(imported.spaces[0].profile.as_deref().unwrap()),
            folder_a
        );
        assert_eq!(
            profiles::folder_name(imported.spaces[1].profile.as_deref().unwrap()),
            folder_b
        );

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn unpinned_today_tabs_do_not_skip_imported_pins() {
        let tabs = [
            (false, "https://today.example/"),
            (true, "https://pinned.example/"),
        ];
        assert!(!has_pinned_url(tabs, "https://today.example/"));
        assert!(has_pinned_url(tabs, "https://pinned.example/"));
        assert!(!has_pinned_url(tabs, "https://new.example/"));
    }
}

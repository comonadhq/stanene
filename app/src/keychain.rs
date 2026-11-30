//! The key in the macOS Keychain that Chromium encrypts cookies and saved
//! passwords with: which item it is kept in, and bringing it over from the
//! item it used to be in.
//!
//! Left alone, Chromium keeps the key in an item called "Chromium Safe
//! Storage", the same for every unbranded Chromium on the Mac. An Stanene that
//! used it shared its key with those, and where one of them had made the
//! item first, macOS asked on Stanene's first launch whether it may read
//! another app's secret. So the engine is told to use an item of Stanene's own
//! ([`item`]), which Stanene makes itself and is never asked about.
//!
//! A profile from before that has everything in it encrypted with the key
//! under the old name. Chromium would not find a key under the new name, make
//! a new one, and read none of it: signed out of every site, with the saved
//! passwords lost. So before the engine starts, the old key is copied to the
//! new name, once.
//!
//! Only for a profile that has been used. On a first run there is nothing to
//! read, and looking at the old name is exactly the question a new user is
//! not to be asked.

use std::{path::Path, sync::Mutex};

use base64::Engine as _;
use ring::{hmac, rand::SecureRandom as _};
use serde_json::{Map, Value};

/// Stanene's own item. Changing either name signs everyone out: the key stays
/// behind under the old one.
const SERVICE: &str = "Stanene Browser Safe Storage";
const ACCOUNT: &str = "Stanene Browser";
const INTEGRITY_SERVICE: &str = "Stanene Browser Profile Integrity";
const INTEGRITY_ACCOUNT: &str = "Stanene Browser";
const INTEGRITY_FIELD: &str = "_integrity";

/// The item Chromium uses when it is not told, and Stanene did up to 0.1.0.
const OLD_SERVICE: &str = "Chromium Safe Storage";
const OLD_ACCOUNT: &str = "Chromium";

/// What Chromium writes in a profile on its first run, so a profile that has
/// it has been used.
const WRITTEN_ON_FIRST_RUN: &str = "Local State";

/// The item the engine is to keep its key in, as service and account names.
pub fn item() -> (String, String) {
    (SERVICE.to_string(), ACCOUNT.to_string())
}

/// Whether the old key is to be looked for: the profile has been used and
/// has no key under the new name yet.
fn old_key_wanted(profile_used: bool, has_new_key: bool) -> bool {
    profile_used && !has_new_key
}

/// Copies the key of a profile from before Stanene had a Keychain item of its
/// own to that item. Has to run before the engine starts, which makes a new
/// key the moment it finds none.
///
/// Whatever goes wrong is logged and left: the engine then does what it
/// would have done without this.
pub fn bring_key_over(profile: &Path) {
    let profile_used = profile.join(WRITTEN_ON_FIRST_RUN).exists();
    if !profile_used {
        return;
    }
    let has_new_key = match store::exists(SERVICE, ACCOUNT) {
        Ok(has) => has,
        Err(status) => {
            log::warn!("could not look for the Keychain item: status {status}");
            return;
        }
    };
    if !old_key_wanted(profile_used, has_new_key) {
        return;
    }
    match store::read(OLD_SERVICE, OLD_ACCOUNT) {
        Ok(Some(key)) => match store::add(SERVICE, ACCOUNT, &key) {
            Ok(()) => log::info!("brought the profile's key over to {SERVICE}"),
            Err(status) => log::warn!("could not save the key as {SERVICE}: status {status}"),
        },
        // A profile that never used the Keychain, such as a development one.
        Ok(None) => {}
        Err(status) => log::warn!("could not read the key in {OLD_SERVICE}: status {status}"),
    }
}

fn cached_integrity_key(
    slot: &Mutex<Option<[u8; 32]>>,
    load: impl FnOnce() -> Option<[u8; 32]>,
) -> Option<[u8; 32]> {
    let mut guard = slot.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    if let Some(key) = *guard {
        return Some(key);
    }
    let key = load()?;
    *guard = Some(key);
    Some(key)
}

pub fn integrity_key() -> Option<[u8; 32]> {
    if crate::dev::hooks_allowed() {
        return None;
    }
    static KEY: Mutex<Option<[u8; 32]>> = Mutex::new(None);
    cached_integrity_key(&KEY, || {
        match store::read(INTEGRITY_SERVICE, INTEGRITY_ACCOUNT) {
            Ok(Some(bytes)) => match <[u8; 32]>::try_from(bytes.as_slice()) {
                Ok(key) => Some(key),
                Err(_) => {
                    log::error!("profile integrity key in Keychain has unexpected length");
                    None
                }
            },
            Ok(None) => {
                let mut key = [0u8; 32];
                if ring::rand::SystemRandom::new().fill(&mut key).is_err() {
                    log::error!("could not generate profile integrity key");
                    return None;
                }
                match store::add(INTEGRITY_SERVICE, INTEGRITY_ACCOUNT, &key) {
                    Ok(()) => Some(key),
                    Err(status) => {
                        log::error!(
                            "could not store profile integrity key in Keychain: status {status}"
                        );
                        None
                    }
                }
            }
            Err(status) => {
                log::error!("could not read profile integrity key from Keychain: status {status}");
                None
            }
        }
    })
}

fn canonical_json(value: &Value, out: &mut String) {
    match value {
        Value::Null | Value::Bool(_) | Value::Number(_) | Value::String(_) => {
            out.push_str(&value.to_string());
        }
        Value::Array(items) => {
            out.push('[');
            for (index, item) in items.iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                canonical_json(item, out);
            }
            out.push(']');
        }
        Value::Object(map) => {
            let mut entries: Vec<(&String, &Value)> = map.iter().collect();
            entries.sort_by_key(|(a, _)| *a);
            out.push('{');
            for (index, (key, val)) in entries.into_iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                out.push_str(&Value::String(key.clone()).to_string());
                out.push(':');
                canonical_json(val, out);
            }
            out.push('}');
        }
    }
}

fn mac_input(domain: &str, map: &Map<String, Value>) -> Vec<u8> {
    let mut filtered = map.clone();
    filtered.remove(INTEGRITY_FIELD);
    let mut payload = String::with_capacity(domain.len() + 64);
    payload.push_str(domain);
    payload.push('\0');
    canonical_json(&Value::Object(filtered), &mut payload);
    payload.into_bytes()
}

pub fn sign_object(key: &[u8; 32], domain: &str, map: &mut Map<String, Value>) {
    let hmac_key = hmac::Key::new(hmac::HMAC_SHA256, key);
    let tag = hmac::sign(&hmac_key, &mac_input(domain, map));
    let encoded = base64::engine::general_purpose::STANDARD.encode(tag.as_ref());
    map.insert(INTEGRITY_FIELD.into(), Value::String(encoded));
}

pub fn verify_object(key: &[u8; 32], domain: &str, map: &Map<String, Value>) -> bool {
    let Some(encoded) = map.get(INTEGRITY_FIELD).and_then(Value::as_str) else {
        return false;
    };
    let Ok(tag) = base64::engine::general_purpose::STANDARD.decode(encoded) else {
        return false;
    };
    let hmac_key = hmac::Key::new(hmac::HMAC_SHA256, key);
    hmac::verify(&hmac_key, &mac_input(domain, map), &tag).is_ok()
}

#[cfg(target_os = "macos")]
mod store {
    //! Generic passwords in the user's login keychain, which is where
    //! Chromium keeps its own.

    use std::ffi::{c_char, c_void};

    /// `errSecItemNotFound`.
    const NOT_FOUND: i32 = -25300;

    #[link(name = "Security", kind = "framework")]
    extern "C" {
        fn SecKeychainFindGenericPassword(
            keychain: *const c_void,
            service_length: u32,
            service: *const c_char,
            account_length: u32,
            account: *const c_char,
            password_length: *mut u32,
            password: *mut *mut c_void,
            item: *mut *const c_void,
        ) -> i32;
        fn SecKeychainAddGenericPassword(
            keychain: *const c_void,
            service_length: u32,
            service: *const c_char,
            account_length: u32,
            account: *const c_char,
            password_length: u32,
            password: *const c_void,
            item: *mut *const c_void,
        ) -> i32;
        fn SecKeychainItemFreeContent(attributes: *const c_void, data: *mut c_void) -> i32;
        #[cfg(test)]
        fn SecKeychainItemDelete(item: *const c_void) -> i32;
    }

    #[link(name = "CoreFoundation", kind = "framework")]
    extern "C" {
        fn CFRelease(object: *const c_void);
    }

    /// Finds an item and gives back a reference to it, without its secret:
    /// macOS only asks the user anything when the secret is read.
    fn find(service: &str, account: &str) -> Result<Option<*const c_void>, i32> {
        let mut item: *const c_void = std::ptr::null();
        // SAFETY: the strings are passed with their lengths, the keychain
        // may be null for the default search list, and the secret is not
        // asked for.
        let status = unsafe {
            SecKeychainFindGenericPassword(
                std::ptr::null(),
                service.len() as u32,
                service.as_ptr().cast(),
                account.len() as u32,
                account.as_ptr().cast(),
                std::ptr::null_mut(),
                std::ptr::null_mut(),
                &mut item,
            )
        };
        match status {
            0 if !item.is_null() => Ok(Some(item)),
            0 | NOT_FOUND => Ok(None),
            other => Err(other),
        }
    }

    pub fn exists(service: &str, account: &str) -> Result<bool, i32> {
        let found = find(service, account)?;
        if let Some(item) = found {
            // SAFETY: a reference `find` was given to hold.
            unsafe { CFRelease(item) };
        }
        Ok(found.is_some())
    }

    /// The secret of an item, or `None` if there is no such item.
    pub fn read(service: &str, account: &str) -> Result<Option<Vec<u8>>, i32> {
        let mut length = 0u32;
        let mut data: *mut c_void = std::ptr::null_mut();
        // SAFETY: as in `find`. What comes back in `data` is `length` bytes
        // that are copied and then freed the way the call asks.
        unsafe {
            let status = SecKeychainFindGenericPassword(
                std::ptr::null(),
                service.len() as u32,
                service.as_ptr().cast(),
                account.len() as u32,
                account.as_ptr().cast(),
                &mut length,
                &mut data,
                std::ptr::null_mut(),
            );
            match status {
                0 if !data.is_null() => {
                    let secret =
                        std::slice::from_raw_parts(data.cast::<u8>(), length as usize).to_vec();
                    SecKeychainItemFreeContent(std::ptr::null(), data);
                    Ok(Some(secret))
                }
                0 | NOT_FOUND => Ok(None),
                other => Err(other),
            }
        }
    }

    /// Makes an item. The app that makes one may read it without the user
    /// being asked, which is the point of making it here.
    pub fn add(service: &str, account: &str, secret: &[u8]) -> Result<(), i32> {
        // SAFETY: as in `find`, and the secret is passed with its length.
        let status = unsafe {
            SecKeychainAddGenericPassword(
                std::ptr::null(),
                service.len() as u32,
                service.as_ptr().cast(),
                account.len() as u32,
                account.as_ptr().cast(),
                secret.len() as u32,
                secret.as_ptr().cast(),
                std::ptr::null_mut(),
            )
        };
        match status {
            0 => Ok(()),
            other => Err(other),
        }
    }

    #[cfg(test)]
    pub fn delete(service: &str, account: &str) -> Result<(), i32> {
        let Some(item) = find(service, account)? else {
            return Ok(());
        };
        // SAFETY: a reference `find` was given to hold.
        unsafe {
            let status = SecKeychainItemDelete(item);
            CFRelease(item);
            match status {
                0 => Ok(()),
                other => Err(other),
            }
        }
    }
}

#[cfg(not(target_os = "macos"))]
mod store {
    pub fn exists(_service: &str, _account: &str) -> Result<bool, i32> {
        Ok(true)
    }

    pub fn read(_service: &str, _account: &str) -> Result<Option<Vec<u8>>, i32> {
        Ok(None)
    }

    pub fn add(_service: &str, _account: &str, _secret: &[u8]) -> Result<(), i32> {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_item_is_not_the_one_every_chromium_shares() {
        assert_eq!(
            item(),
            (
                "Stanene Browser Safe Storage".to_string(),
                "Stanene Browser".to_string()
            )
        );
        assert_ne!(SERVICE, OLD_SERVICE);
    }

    #[test]
    fn a_new_user_is_never_asked_about_the_old_key() {
        assert!(!old_key_wanted(false, false));
        assert!(!old_key_wanted(false, true));
    }

    #[test]
    fn a_used_profile_gets_its_key_once() {
        assert!(old_key_wanted(true, false));
        assert!(!old_key_wanted(true, true));
    }

    #[test]
    fn signed_objects_detect_tampering_and_domain_swaps() {
        let key = [7u8; 32];
        let mut map = serde_json::json!({ "agents": true, "version": 1 })
            .as_object()
            .unwrap()
            .clone();
        assert!(!verify_object(&key, "settings", &map));
        sign_object(&key, "settings", &mut map);
        assert!(verify_object(&key, "settings", &map));
        assert!(!verify_object(&key, "installed", &map));
        map.insert("agents".into(), Value::Bool(false));
        assert!(!verify_object(&key, "settings", &map));
    }

    #[test]
    fn failed_integrity_key_lookup_is_not_cached() {
        let slot = Mutex::new(None);
        let mut calls = 0;
        assert_eq!(
            cached_integrity_key(&slot, || {
                calls += 1;
                None
            }),
            None
        );
        let key = [42u8; 32];
        assert_eq!(
            cached_integrity_key(&slot, || {
                calls += 1;
                Some(key)
            }),
            Some(key)
        );
        assert_eq!(
            cached_integrity_key(&slot, || {
                calls += 1;
                Some([0u8; 32])
            }),
            Some(key)
        );
        assert_eq!(calls, 2);
    }

    /// Makes, reads and deletes an item in the login keychain of whoever
    /// runs it, so it is run by hand:
    /// `cargo test -p stanene-browser keychain -- --ignored`.
    #[cfg(target_os = "macos")]
    #[test]
    #[ignore = "writes to the login keychain"]
    fn an_item_made_here_reads_back() {
        let service = format!("Stanene Browser Test Storage {}", std::process::id());
        let account = "Stanene Browser Test";
        assert_eq!(store::exists(&service, account), Ok(false));
        assert_eq!(store::read(&service, account), Ok(None));
        store::add(&service, account, b"a key").unwrap();
        assert_eq!(store::exists(&service, account), Ok(true));
        assert_eq!(store::read(&service, account), Ok(Some(b"a key".to_vec())));
        store::delete(&service, account).unwrap();
        assert_eq!(store::exists(&service, account), Ok(false));
    }
}

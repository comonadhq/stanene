//! Picture in Picture, the way Arc does it: leaving a tab with a video you
//! are watching floats the video above everything, and coming back to the tab
//! puts it back in the page.
//!
//! A page may only start Picture in Picture on a click, so the request is made
//! as one (see `Webview::eval_as_user`). A page given a click can do whatever
//! a click allows, such as open a window, and for a few seconds after. Nothing
//! Stanene can see tells a page that would from one with a video: what a page
//! says about its own sound is only the page's word (see `audio.rs`). So a
//! site only gets this once the Picture in Picture command has floated a
//! video on it, which is the user's own click. From then on its videos float
//! by themselves, until the site is forgotten under Site permissions in
//! Settings. A private window keeps nothing, so nothing floats by itself
//! there.
//!
//! A tab in a call is left alone: its own window follows it. Only the page's
//! own document is looked at, so a video inside another site's frame, such as
//! an embedded player, stays where it is.

use std::time::{Duration, Instant};

use gpui::{App, Context};
use gpui_cef::MediaPermissions;

use super::BrowserWindow;
use crate::{
    site_settings::{self, Verdict},
    url::display_host,
};

/// Floats the largest video that is showing and playing with its sound on.
/// The video says `asked` until it is up, since [`LAND`] can come first.
const FLOAT: &str = r#"(() => {
  if (document.pictureInPictureElement) return;
  const area = video => video.clientWidth * video.clientHeight;
  const watched = [...document.querySelectorAll('video')]
    .filter(video => !video.paused && !video.ended && video.readyState > 2 && area(video) > 0)
    .filter(video => !video.muted && video.volume > 0 && !video.disablePictureInPicture)
    .sort((a, b) => area(b) - area(a))[0];
  if (!watched) return;
  watched.embedderFloat = 'asked';
  const forget = () => { delete watched.embedderFloat; };
  watched.addEventListener('leavepictureinpicture', forget, { once: true });
  watched.requestPictureInPicture().then(() => {
    if (watched.embedderFloat === 'landed') document.exitPictureInPicture().catch(() => {});
    else watched.embedderFloat = 'up';
  }, forget);
})()"#;

/// Puts back a video that [`FLOAT`] floated, or will not let it up if it is
/// still on its way. One the page or the user floated stays up.
const LAND: &str = r#"(() => {
  for (const video of document.querySelectorAll('video')) {
    if (video.embedderFloat === 'asked') video.embedderFloat = 'landed';
    else if (video.embedderFloat === 'up' && document.pictureInPictureElement === video) {
      document.exitPictureInPicture().catch(() => {});
    }
  }
})()"#;

/// What a page says when the command has put a video of its up.
const UP_MESSAGE: &str = "embedder-pip:up";
/// How long it has to say so. A video is up well within a second.
const UP_WAIT: Duration = Duration::from_secs(5);
/// Where [`TOGGLE`] says it.
const SAY_UP: &str = "SAY_UP";

/// The command: puts back whatever is floating, or else floats the video that
/// is playing, or failing that the largest, and says when that one is up.
const TOGGLE: &str = r#"(() => {
  if (document.pictureInPictureElement) {
    document.exitPictureInPicture().catch(() => {});
    return;
  }
  const area = video => video.clientWidth * video.clientHeight;
  const playing = video => (video.paused || video.ended ? 0 : 1);
  const video = [...document.querySelectorAll('video')]
    .filter(video => video.readyState > 0 && !video.disablePictureInPicture)
    .sort((a, b) => playing(b) - playing(a) || area(b) - area(a))[0];
  if (video) video.requestPictureInPicture().then(() => { SAY_UP; }, () => {});
})()"#;

/// The command was used on a page, which has yet to say a video went up.
pub(super) struct FloatAsked {
    tab: u64,
    /// The site it was used on, as `site_settings` keeps sites.
    origin: String,
    at: Instant,
}

/// What a site is allowed once the command has been used on it, as it is
/// kept and listed with the site's other permissions.
fn floating() -> MediaPermissions {
    MediaPermissions {
        other: Some("float videos"),
        ..Default::default()
    }
}

impl BrowserWindow {
    /// Whether the page in this tab may be given a click to float its video.
    fn may_float(&self, id: u64, cx: &App) -> bool {
        // Sound first: it is the cheap one, and rules out nearly every tab.
        if !crate::settings::current().float_videos || !self.page_ui.audio.is_audible(id) {
            return false;
        }
        let Some(tab) = self.all_tabs().find(|tab| tab.id == id) else {
            return false;
        };
        let verdict = site_settings::verdict(&tab.url(cx), &floating());
        let verdict = match self.is_private() {
            true => site_settings::in_private(verdict),
            false => verdict,
        };
        verdict == Verdict::Allow
    }

    /// A tab is about to stop showing. If a video in it is being watched, and
    /// its site is one that floats, it floats.
    pub(super) fn float_video_of(&self, id: u64, cx: &App) {
        if !self.may_float(id, cx) {
            return;
        }
        let tab = self.all_tabs().find(|tab| tab.id == id);
        let Some(webview) = tab.and_then(|tab| tab.webview.as_ref()) else {
            return;
        };
        let webview = webview.read(cx);
        // A call pops out as a window of its own, with the whole page in it.
        if !webview.media_access().any() {
            webview.eval_as_user(FLOAT);
        }
    }

    /// A tab shows again. A video floated from it goes back in.
    pub(super) fn land_video_of(&self, id: u64, cx: &App) {
        let tab = self.all_tabs().find(|tab| tab.id == id);
        if let Some(webview) = tab.and_then(|tab| tab.webview.as_ref()) {
            webview.read(cx).eval(LAND);
        }
    }

    /// The tab showing and the other half of its split, if it has one.
    fn tabs_showing(&self) -> impl Iterator<Item = u64> {
        let partner = self.active.and_then(|active| self.partner_in_view(active));
        self.active.into_iter().chain(partner)
    }

    /// What is showing is about to give way to another tab or space.
    pub(super) fn float_videos_showing(&self, cx: &App) {
        for id in self.tabs_showing() {
            self.float_video_of(id, cx);
        }
    }

    /// What was put away is showing again.
    pub(super) fn land_videos_showing(&self, cx: &App) {
        for id in self.tabs_showing() {
            self.land_video_of(id, cx);
        }
    }

    /// The Picture in Picture command, for the page showing.
    pub(super) fn toggle_picture_in_picture(&mut self, cx: &mut Context<Self>) {
        let Some((id, url, webview)) = self
            .active_tab()
            .and_then(|tab| Some((tab.id, tab.url(cx), tab.webview.clone()?)))
        else {
            return;
        };
        let say_up = gpui_cef::post_message_script(&format!("{UP_MESSAGE:?}"));
        webview
            .read(cx)
            .eval_as_user(&TOGGLE.replace(SAY_UP, &say_up));
        let web = url.starts_with("https://") || url.starts_with("http://");
        let origin = site_settings::origin_of(&url).filter(|_| web && !self.is_private());
        self.float_asked = origin.map(|origin| FloatAsked {
            tab: id,
            origin,
            at: Instant::now(),
        });
    }

    /// A page saying the command put its video up. Only heard from the page
    /// the command was just used on, and all it can earn by it is what the
    /// user was after there: that site's videos float by themselves from now
    /// on. A command that floated nothing earns the site nothing.
    pub(super) fn on_float_answer(&mut self, id: u64, message: &str, cx: &mut Context<Self>) {
        if message != UP_MESSAGE {
            return;
        }
        let Some(asked) = self.float_asked.take_if(|asked| asked.tab == id) else {
            return;
        };
        let url = self.all_tabs().find(|tab| tab.id == id);
        let url = url.map(|tab| tab.url(cx)).unwrap_or_default();
        let same_site = site_settings::origin_of(&url).as_deref() == Some(asked.origin.as_str());
        let new_here = site_settings::verdict(&url, &floating()) == Verdict::Ask;
        if asked.at.elapsed() > UP_WAIT || !same_site || !new_here {
            return;
        }
        site_settings::remember(&url, &floating(), true);
        if crate::settings::current().float_videos {
            let site = display_host(&url);
            self.show_toast(
                format!("Videos on {site} now float when you leave their tab"),
                cx,
            );
        }
    }
}

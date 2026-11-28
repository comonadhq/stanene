// The hidden page of Stanene's own extension. It does for the browser what only
// an extension can: find out each page's tab id, and turn extensions on and
// off without losing their data, which uninstalling would. It also carries
// messages between the browser and Stanene's own pages, and looks things up in
// what only extensions can reach: history, and the privacy switches.
const toBrowser = (message) => console.debug(`gpui-cef:message:${JSON.stringify(message)}`);
const manage = new BroadcastChannel('stanene-manage');

const pages = new BroadcastChannel('stanene-pages');
// How many pages of history go in one console line.
const HISTORY_LINE = 200;

manage.onmessage = ({ data }) => toBrowser({ manage: data });

// Pages hear each other on this channel too: only their requests name a page.
pages.onmessage = ({ data }) => {
  if (data.page) toBrowser({ page: data });
};

window.__embedderPage = (state) => pages.postMessage(state);

window.__embedderManage = (state) => manage.postMessage(state);

window.__embedderTargets = async () => {
  const targets = (await chrome.debugger.getTargets())
    .filter((target) => target.tabId !== undefined)
    .map((target) => [target.id, target.tabId]);
  toBrowser(targets);
};

window.__embedderSetEnabled = async (id, enabled) => {
  await chrome.management.setEnabled(id, enabled);
  toBrowser({ enabled: id, on: enabled });
};

window.__embedderHistory = async (text, startTime, maxResults) => {
  const items = await chrome.history.search({ text, startTime, maxResults });
  for (let at = 0; at < items.length; at += HISTORY_LINE) {
    const history = items
      .slice(at, at + HISTORY_LINE)
      .map(({ url, title, visitCount, typedCount, lastVisitTime }) => (
        { url, title, visitCount, typedCount, lastVisitTime }
      ));
    toBrowser({ history });
  }
};

// One page, out of this profile's history for good.
window.__embedderForget = async (url) => {
  await chrome.history.deleteUrl({ url });
};

window.__embedderPrivacy = async ({ blockThirdPartyCookies, doNotTrack }) => {
  try {
    const { websites } = chrome.privacy;
    await websites.thirdPartyCookiesAllowed.set({ value: !blockThirdPartyCookies });
    await websites.doNotTrackEnabled.set({ value: doNotTrack });
  } catch (error) {
    toBrowser({ privacyError: String(error) });
  }
};

toBrowser({ ready: true });

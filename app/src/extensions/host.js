// The hidden page Stanene keeps open for each extension: the one place that both
// has the extension's APIs and is reachable from the browser. Extension code
// talks to it over a BroadcastChannel (see shim.js); it talks to the browser
// through console lines, and the browser answers by running __embedder* here.
//
// An extension that opens all its files to the web opens this one too. Framed
// in a site it could do nothing the browser would hear, so it does nothing.
if (window !== window.top) throw new Error('Not the host page');

const channel = new BroadcastChannel('stanene-bridge');
const stored = localStorage.getItem('stanene.listening');
const listening = new Set(stored ? JSON.parse(stored) : []);
const toBrowser = (message) => console.debug(`gpui-cef:message:${JSON.stringify(message)}`);
const seen = new Set();

channel.onmessage = ({ data }) => {
  if (data.kind === 'call') {
    channel.postMessage({ kind: 'ack', id: data.id });
    // A repeat of a call that crossed with its ack.
    if (seen.has(data.id)) return;
    seen.add(data.id);
    toBrowser({ id: data.id, method: data.method, args: data.args });
  } else if (data.kind === 'listen' && !listening.has(data.name)) {
    listening.add(data.name);
    localStorage.setItem('stanene.listening', JSON.stringify([...listening]));
  }
};

// A call the browser keeps for later, as a popup asked for during a first
// run: the extension waits longer for it.
window.__embedderHold = (id) => channel.postMessage({ kind: 'hold', id });

window.__embedderReply = (id, value, error) => {
  seen.delete(id);
  channel.postMessage({ kind: 'reply', id, value, error });
};

// Only events something listens for, or every tab change would wake every
// extension's service worker.
window.__embedderEvent = (name, args) => {
  if (listening.has(name)) {
    chrome.runtime.sendMessage({ __embedder: 'event', name, args }).catch(() => {});
  }
};

channel.postMessage({ kind: 'hello' });

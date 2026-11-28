// The Downloads page. File names and addresses come from websites, and buttons
// only ever name a download by the browser's own key.
const list = document.getElementById('list');
const empty = document.getElementById('empty');
const clear = document.getElementById('clear');

const button = (label, action, key) => {
  const node = stanene.node('button', '', label);
  node.onclick = () => stanene.send(action, { key });
  return node;
};

const controls = ({ key, state }) => {
  if (state === 'active') return [button('Pause', 'pause', key), button('Cancel', 'cancel', key)];
  if (state === 'paused') return [button('Resume', 'resume', key), button('Cancel', 'cancel', key)];
  if (state === 'complete') return [button('Open', 'open', key), button('Show in Finder', 'reveal', key), button('Remove', 'forget', key)];
  return [button('Remove', 'forget', key)];
};

const row = (item) => {
  const node = stanene.node('div', 'row');
  const about = stanene.node('div');
  about.append(stanene.node('div', 'title', item.name), stanene.node('p', 'note', item.status));
  if ((item.state === 'active' || item.state === 'paused') && item.total > 0) {
    const bar = stanene.node('progress');
    bar.max = item.total;
    bar.value = item.received;
    about.append(bar);
  }
  node.append(about, ...controls(item));
  return node;
};

stanene.listen(({ downloads }) => {
  list.replaceChildren(...downloads.map(row));
  list.hidden = downloads.length === 0;
  empty.hidden = downloads.length > 0;
  clear.hidden = !downloads.some(({ state }) => state !== 'active' && state !== 'paused');
});

clear.onclick = () => stanene.send('forget-finished');
stanene.send('load');

// The reader page. The article started out in a web page, so it is built from
// the plain blocks reader.rs lets through, with nodes and text. There is no
// markup anywhere in it.
const id = Number(new URLSearchParams(location.search).get('id'));
const element = (name) => document.getElementById(name);

const run = (part) => {
  if (part.t === '\n') return stanene.node('br');
  let node = document.createTextNode(part.t);
  for (const [style, tag] of [['c', 'code'], ['i', 'em'], ['b', 'strong']]) {
    if (part[style]) {
      const wrapper = stanene.node(tag);
      wrapper.append(node);
      node = wrapper;
    }
  }
  if (stanene.isWeb(part.h ?? '')) {
    const link = stanene.node('a');
    link.href = part.h;
    link.append(node);
    node = link;
  }
  return node;
};

const block = (part) => {
  if (part.k === 'img') {
    const image = stanene.node('img');
    image.src = part.src;
    image.alt = part.alt;
    image.referrerPolicy = 'no-referrer';
    return image;
  }
  if (part.k === 'pre') {
    const pre = stanene.node('pre');
    pre.append(stanene.node('code', '', part.t));
    return pre;
  }
  if (part.k === 'ul' || part.k === 'ol') {
    const list = stanene.node(part.k);
    list.append(...part.items.map((item) => {
      const entry = stanene.node('li');
      entry.append(...item.map(run));
      return entry;
    }));
    return list;
  }
  const node = stanene.node(part.k === 'quote' ? 'blockquote' : part.k);
  node.append(...part.c.map(run));
  return node;
};

// Every reader page hears every answer.
stanene.listen(({ id: answered, article }) => {
  if (answered !== id) return;
  element('gone').hidden = Boolean(article);
  if (!article) return;
  document.title = article.title || 'Reader';
  element('site').textContent = article.site;
  element('title').textContent = article.title;
  element('byline').textContent = article.byline;
  element('body').replaceChildren(...article.blocks.map(block));
  if (stanene.isWeb(article.url)) {
    element('original').href = article.url;
    element('original').hidden = false;
  }
});

stanene.send('load', { id });

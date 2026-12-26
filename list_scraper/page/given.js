/*
 * Pages given by hand: copied on their site (Ctrl+A, Ctrl+C) and pasted here, or
 * saved in a file.
 */

const isAddress = text => /^\s*(https?:\/\/\S+\s*)+$/.test(text);

/** The site that most of the links of a page lead to */
function hostIn(page) {
  const saved = /saved from url=\(\d+\)https?:\/\/(?:www\.)?([^/\s]+)|^Snapshot-Content-Location: https?:\/\/(?:www\.)?([^/\s]+)/im.exec(page.slice(0, 5000));
  if (saved) return saved[1] ?? saved[2];
  const hosts = new Map();
  for (const [, host] of page.matchAll(/<a\s[^>]*?href=["']?https?:\/\/(?:www\.)?([^/"'\s>?#]+)/gi)) {
    hosts.set(host, (hosts.get(host) ?? 0) + 1);
  }
  return [...hosts].sort(([, one], [, other]) => other - one)[0]?.[0] ?? "";
}

/**
 * given(page, its site, its file) is called with each page, moved(addresses) with those
 * that are dropped or pasted, and tooShort() when what is pasted is not a page.
 * chooser: a field where files can be chosen too.
 */
export function readGiven(chooser, { given, moved, tooShort }) {
  const readFiles = async files => {
    for (const file of files) {
      const page = await file.text();
      given(page, hostIn(page), file.name);
    }
  };
  chooser.addEventListener("change", async () => {
    await readFiles([...chooser.files]);
    chooser.value = "";
  });

  document.addEventListener("paste", event => {
    const text = event.clipboardData.getData("text").trim();
    const isField = Boolean(event.target.closest("input"));
    const page = /^<(!doctype|html)\b/i.test(text) ? text : event.clipboardData.getData("text/html");
    if (isAddress(text)) {
      if (!isField) moved(text.split(/\s+/));  // otherwise, it is for this field
    } else if (page.length >= 1500) {
      event.preventDefault();
      given(page, hostIn(page));
    } else if (!isField) {
      tooShort();
    }
  });

  document.addEventListener("dragover", event => event.preventDefault());
  document.addEventListener("drop", event => {
    event.preventDefault();
    const { files } = event.dataTransfer, address = event.dataTransfer.getData("text/uri-list").split("\n")[0].trim();
    if (files.length) readFiles([...files]);
    else if (isAddress(address)) moved([address]);
  });
}

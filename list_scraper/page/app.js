/* The form, and how each site is read */

import { readGiven } from "./given.js";
import * as results from "./results.js";
import { $, isFrench, make, many, number, recall, remember, say, setLanguage } from "./tools.js";

const TOKEN = document.querySelector("meta[name=token]").content;

// The endings that the reader can do something about, and those that say why a list is not whole
const TOLD = new Set(["stopped", "empty", "missing", "silent", "not a page", "card", "not an address", "broken", "closed"]);
const CUT = new Set(["pages", "stopped", "lost", "broken", "closed"]);

let sites = [];  // those that were asked for, in the order of the form
let round = 0;   // tells a search from the others: its sites never replace one another

const unread = () => ({
  read: [],           // its lines, null for the repeated ones
  before: 0,          // how many there were when the last reading started
  known: new Set(),
  pages: 0, seconds: 0,
  lists: [],          // the lists of its first page: [number of lines, first line]
  list: 1,            // the one that is read
  following: null,    // address of the next page
  sure: false,        // whether the site says that there is one
  reading: null,      // what can stop the reading in progress
  started: 0,
  doing: "", until: 0, ended: "", detail: "",
  page: null,         // the page itself, when it was given by hand
});
/** Where the lines come from */
const unknown = () => ({
  from: "",           // the site that was read
  isElsewhere: false, // whether it is another one than the one that was asked for
  source: "",         // address of the first page
  words: "",          // what was searched for, when it is not what was typed
  isOpened: false,    // whether the reader opened it in a window
});

const short = address => address.replace(/^(https?:\/\/)?(www\.)?/, "").replace(/\/$/, "");
const hostOf = address => short(address).split(/[/?#]/)[0].toLowerCase();

/** "shop.example.co.uk" is a part of "example.co.uk" */
function domainOf(host) {
  const parts = host.split("."), isShared = parts.length > 2 && /^(com?|org|net|gov|gob|gouv|edu|ac|or|ne)$/.test(parts.at(-2));
  return parts.slice(isShared ? -3 : -2).join(".");
}

const ask = (path, order, signal) => fetch(path, {
  method: "POST", headers: { "X-Token": TOKEN }, signal, body: JSON.stringify(order),
});

// -------------------------------------------------------------------- the form

const fields = () => [...$("addresses").querySelectorAll("input")];

function addField(address = "") {
  const input = make("input", { type: "text", inputMode: "url", spellcheck: false, autocapitalize: "off", value: address });
  const row = make("div", {}, input, make("button", {
    type: "button", className: "link",
    onclick() {
      row.remove();
      drawForm();
    },
  }));
  $("addresses").append(row);
  drawForm();
  return input;
}

function drawForm() {
  fields().slice(1).forEach((input, i) => {
    input.placeholder = say("addressHint");
    input.setAttribute("aria-label", say("otherAddress", { n: number(i + 2) }));
    input.nextElementSibling.textContent = say("remove");
  });
}

/** Several addresses pasted at once make several fields */
$("addresses").addEventListener("paste", event => {
  const all = event.clipboardData.getData("text").match(/https?:\/\/\S+/g) ?? [];
  if (all.length < 2) return;
  event.preventDefault();
  event.target.value = all[0];
  all.slice(1).forEach(addField);
});

function fill(addresses, search) {
  $("addresses").replaceChildren(...[...$("addresses").children].slice(0, 2));
  $("address").value = addresses[0] ?? "";
  addresses.slice(1).forEach(addField);
  $("search").value = search;
}

const queryNow = () => JSON.stringify([$("search").value.trim(), $("count").value, $("selector").value.trim()]);

function search() {
  const addresses = [...new Set(fields().map(input => input.value.trim()).filter(Boolean))];
  if (!addresses.length) return $("address").focus();
  const query = queryNow();
  const isKept = site => addresses.includes(site.address) && site.query === query && site.known.size;
  // Another site to compare is added to what is there. Any other search starts again, but for the pages given by hand
  const isNew = addresses.some(address => !sites.some(site => site.address === address && isKept(site)));
  const kept = sites.filter(site => isKept(site) && (isNew || site.page));
  if (!kept.length) {
    results.forget();
    round = Date.now();
  }
  sites.filter(site => !kept.includes(site)).forEach(remove);
  sites = addresses.map(address => kept.find(site => site.address === address) ?? newSite(address, query));
  $("sites").replaceChildren(...sites.map(site => site.part.element));
  keepRecent();
  sites.filter(site => !site.known.size).forEach(site => read(site));
}

$("ask").addEventListener("submit", event => {
  event.preventDefault();
  search();
});
$("add").addEventListener("click", () => addField().focus());
$("more").addEventListener("click", () => {
  $("advanced").hidden = !$("advanced").hidden;
  $("more").setAttribute("aria-expanded", !$("advanced").hidden);
});

// -------------------------------------------------------------------- the sites

/** isFile: whether the address is only the name of a file */
function newSite(address, query, isFile = false) {
  const part = {
    text: make("p"),
    detail: make("p", { className: "small" }),
    bar: make("progress"),
    stop: make("button", { type: "button" }),
    again: make("button", { type: "button", className: "link" }),
    lists: make("select"),
  };
  part.choice = make("label", {}, part.listName = make("span"), " ", part.lists);
  part.element = make("li", {}, make("div", {}, part.text, part.detail, part.bar),
    make("div", { className: "actions" }, part.choice, part.again, part.stop));
  const site = { address, query, isFile, host: isFile ? address : hostOf(address), part, ...unread(), ...unknown() };

  part.stop.addEventListener("click", () => site.reading?.abort());
  part.again.addEventListener("click", () => read(site, { answer: site.isOpened ? "open" : "" }));
  part.lists.addEventListener("change", () => read(site, { list: Number(part.lists.value), page: site.page, here: !site.page }));
  return site;
}

function remove(site) {
  site.reading?.abort();
  site.reading = null;
  questions = questions.filter(one => one.site !== site);
  if (asked?.site === site) $("passage").close("");
}

/**
 * list: which one of the page; here: on the page that was read; goOn: to add the next pages
 * to what was read; page: its HTML, when it was copied or saved; answer: what the reader
 * said about a site that does not show its list to programs, "open" or "elsewhere"
 */
async function read(site, { list = 1, here = false, goOn = false, page = null, answer = "" } = {}) {
  site.reading?.abort();
  if (!goOn) Object.assign(site, unread(), { list, lists: site.lists }, here ? {} : unknown());
  const mine = new AbortController(), { following: next, page: lastPage } = site;
  let mayOpen = false;
  Object.assign(site, {
    page, reading: mine, started: Date.now(), before: site.read.length,
    doing: "asking", until: 0, ended: "", detail: "", following: null,
  });
  show();

  let why = "closed";
  try {
    const said = await ask("read", {
      url: page ? site.address : goOn ? next : here ? site.source : site.address, following: goOn && !page,
      here, list, page, answer, round, beside: sites.map(one => one.address),
      count: Number($("count").value), search: $("search").value.trim(), card: $("selector").value.trim(),
    }, mine.signal);
    if (said.ok) {
      const pieces = said.body.pipeThrough(new TextDecoderStream()).getReader();
      let rest = "";
      for (let { value, done } = await pieces.read(); !done; { value, done } = await pieces.read()) {
        const events = (rest + value).split("\n");
        rest = events.pop();
        for (const text of events) {
          const event = JSON.parse(text);
          mayOpen ||= Boolean(event.confirm);
          happen(site, event);
        }
      }
    }
  } catch {
    if (mine.signal.aborted) why = "stopped";
  }
  if (site.reading !== mine) return;  // read again in the meantime
  site.reading = null;
  site.ended ||= why;
  if (page && !site.read.slice(site.before).some(Boolean)) {
    Object.assign(site, { page: lastPage, following: next });
    tellReader(say(site.ended === "all" ? "gaveSame" : "notAList"));
  }
  if (!["all", "same", "lost", "shown"].includes(site.ended)) site.following ??= next;  // to be asked again
  if (mayOpen && (goOn || !site.known.size)) questions.push({ site, goOn });
  show();
  askReader();
}

// ----------------------------------------- the sites that only show their list to people

let questions = [], asked = null;

/** One question at a time, and none while the reader answers a site in its window */
function askReader() {
  if (asked || !questions.length || sites.some(site => site.reading && site.doing === "opened")) return;
  asked = questions.shift();
  const { site, goOn } = asked;
  $("who").textContent = say("closedSite", { site: site.from || site.host });
  $("elsewhere").textContent = say(goOn ? "notNow" : "lookElsewhere");
  $("passage").showModal();
}
for (const name of ["open", "elsewhere"]) $(name).addEventListener("click", () => $("passage").close(name));
$("passage").addEventListener("cancel", event => {
  event.preventDefault();
  $("passage").close("");
});
$("passage").addEventListener("close", () => {
  const { site, goOn } = asked, answer = $("passage").returnValue;
  asked = null;
  if (sites.includes(site) && (answer === "open" || answer === "elsewhere" && !goOn)) read(site, { answer, goOn });
  else show();
  askReader();
});

function happen(site, event) {
  if (event.what === "page") {
    addPage(site, event);
  } else if (event.what === "end") {
    site.ended = event.why;
    site.detail = event.detail;
  } else if (event.what === "wait") {
    if (event.seconds > 3) site.until = Date.now() + 1000 * event.seconds;
  } else if (event.what === "search") {
    site.doing = "searching";
  } else if (event.what === "open") {
    site.doing = "opened";
    site.isOpened = true;
  } else if (event.what === "leave") {
    site.doing = "searching";
    site.isOpened = false;
  }
  draw(site);
}

function addPage(site, { url, items, aside, seconds, others, following, sure, elsewhere, words }) {
  if (site.page && /^https?:/.test(url)) Object.assign(site, { host: hostOf(url), isFile: false });
  if (!site.before && !site.read.length) {
    site.source = url;
    site.isOpened = site.doing === "opened";
    if (words) site.words = words;
    if (elsewhere) site.isElsewhere = true;
  }
  const host = site.from = hostOf(url) || site.host;
  site.seconds += seconds;
  site.following = following;
  site.sure = sure;
  site.doing = "reading";
  if (others.length && !site.before) site.lists = others;
  for (const item of items) {
    const key = JSON.stringify(item);
    site.read.push(site.known.has(key) ? null : { site, host, item, off: false });
    site.known.add(key);
  }
  // The same page may be given twice
  if (!site.page || site.read.slice(-items.length).some(Boolean)) site.pages++;
  const off = new Set(aside);
  site.read.slice(site.before).forEach((line, i) => {
    if (line) line.off = off.has(i);
  });
  show();
}

// ----------------------------------------------------------------- what is shown

const linesOf = site => site.read.filter(Boolean);

/** Whether the reader has not said yet what to do with a site */
const isAsked = site => [asked, ...questions].some(one => one?.site === site);

/** What is happening on a site, as [text, detail] */
function describe(site) {
  const count = linesOf(site).length, soFar = count ? say("soFar", { results: many(count, "result") }) : "";
  if (site.reading) {
    const left = Math.ceil((site.until - Date.now()) / 1000), n = number(site.pages + 1);
    return [left > 0 ? say("waiting", { n, s: number(left) }) : say(site.doing, { n }), soFar];
  }
  const reason = say(site.ended || "closed", { detail: site.detail });
  if (!count) return [isAsked(site) ? say("yourTurn") : TOLD.has(site.ended) ? reason : say("none"), ""];
  const isSame = site.before && !site.page && site.read.slice(site.before).every(line => !line) && ["all", "same"].includes(site.ended);
  return [say("facts", { results: many(count, "result"), pages: many(site.pages, "page"), time: number(site.seconds, 1) }),
    [site.isElsewhere ? say("insteadOf", { site: site.host }) : "", site.words ? say("withWords", { words: site.words }) : "",
      isSame ? say("noMore") : CUT.has(site.ended) ? reason : ""].filter(Boolean).join(" ")];
}

function draw(site) {
  const { text, detail, bar, stop, again, lists, listName, choice } = site.part;
  const count = site.known.size, [first, second] = describe(site);
  text.replaceChildren(make("b", {}, count && site.from || site.host || say("site")), ` : ${first}`.replace(" :", isFrench() ? "\u00a0:" : ":"));
  detail.textContent = second;
  bar.hidden = !site.reading;
  stop.hidden = !site.reading;
  stop.textContent = say("stop");
  again.hidden = Boolean(site.reading || site.page);
  again.textContent = say("again");
  // Of the pages given by hand, only the last one could be read again
  choice.hidden = site.lists.length < 2 || Boolean(site.reading) || !count || site.isOpened || Boolean(site.page && site.pages > 1);
  listName.textContent = say("whichList");
  lists.replaceChildren(...site.lists.map(([size, title], i) => make("option", { value: i + 1 },
    say("list", { n: i + 1, results: many(size, "result"), first: title }))));
  lists.value = site.list;
}

/** Everything again, after the lines have changed */
function show() {
  const lines = sites.flatMap(linesOf);
  sites.forEach(draw);
  results.setLines(lines);
  $("results").hidden = !lines.length;
  $("welcome").hidden = Boolean(sites.length);
  const several = sites.length > 1, n = number(Number($("count").value));
  $("next").replaceChildren(...sites.filter(site => site.following && !site.reading && site.known.size)
    .map(site => make("button", { type: "button", onclick: () => read(site, { goOn: true, list: site.list, answer: site.isOpened ? "open" : "" }) },
      say((site.sure ? "more" : "tryMore") + (several ? "From" : ""), { n, site: site.from }))));
}

$("count").addEventListener("change", () => show());
setInterval(() => sites.filter(site => site.reading).forEach(draw), 1000);

// -------------------------------------------------------- pages given by hand

/** The site that a page is for: the one it comes from, or else one that gave nothing */
const ownerOf = host => sites.find(site => !site.reading && domainOf(site.from || site.host) === domainOf(host))
  ?? sites.find(site => !site.reading && !site.known.size);

function addPageGiven(page, host, file = "") {
  tellReader("");
  const owner = ownerOf(host);
  if (owner) {
    questions = questions.filter(one => one.site !== owner);
    return read(owner, { page, goOn: owner.known.size > 0 });
  }
  const isAlone = !sites.some(site => site.page || site.reading);
  if (isAlone) {
    sites.forEach(remove);
    sites = [];
    results.forget();
  }
  const site = newSite(host || file, queryNow(), !host);
  sites.push(site);
  $("sites").replaceChildren(...sites.map(one => one.part.element));
  read(site, { page });
}

readGiven($("file"), {
  given: addPageGiven,
  moved(addresses) {
    for (const address of addresses) {
      const free = fields().find(input => !input.value.trim()) ?? addField();
      free.value = address;
    }
    search();
  },
  tooShort: () => tellReader(say("notAPage")),
});

// ---------------------------------------------------------------------- saving

let quiet = 0;
function tellReader(text) {
  $("said").textContent = text;
  clearTimeout(quiet);
  quiet = setTimeout(() => { $("said").textContent = ""; }, 3000 + 50 * text.length);
}

/** The name of a file, after the sites and the day */
function fileName(kind) {
  const names = sites.filter(site => site.known.size).map(site => site.from.replace(/\.[^.]*$/, "")).join("-");
  const words = $("search").value.trim();
  const now = new Date(), day = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(n => String(n).padStart(2, "0"));
  const name = [names, words, ...day].filter(Boolean).join("-").normalize("NFD").replace(/\p{M}/gu, "");
  return `${name.replace(/[^\w-]+/g, "-").slice(0, 80)}.${kind}`;
}

$("downloads").addEventListener("click", async ({ target }) => {
  const { kind } = target.dataset;
  if (!kind) return;
  const { columns, rows } = results.toSave();
  if (kind === "copy") {
    const write = value => value === null ? "" : typeof value === "number" ? String(value).replace(".", isFrench() ? "," : ".")
      : value.replace(/\s+/g, " ");
    try {
      await navigator.clipboard.writeText([columns.map(([, title]) => title), ...rows].map(row => row.map(write).join("\t")).join("\n"));
      tellReader(say("copied"));
    } catch {
      tellReader(say("notCopied"));
    }
    return;
  }
  const name = fileName(kind);
  try {
    const answer = await ask("save", { kind, columns, rows, french: isFrench() });
    if (!answer.ok) throw new Error(answer.statusText);
    const url = URL.createObjectURL(await answer.blob());
    make("a", { href: url, download: name }).click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    tellReader(say("saved", { name }));
  } catch {
    tellReader(say("notSaved"));
  }
});

results.start({
  changed() {},
  async rates() {
    try {
      const answer = await ask("rates", {});
      if (answer.ok) return await answer.json();
    } catch { /* said below */ }
    tellReader(say("noRates"));
    return null;
  },
});

// ----------------------------------------------------------------- the first screen

function keepRecent() {
  const all = sites.map(site => site.address), words = $("search").value.trim();
  const others = (recall("recent") ?? []).filter(one => one.search !== words || !one.all.every(url => all.includes(url)));
  remember("recent", [{ all, search: words }, ...others].slice(0, 6));
}

function drawWelcome() {
  const recent = recall("recent") ?? [];
  $("recent").hidden = !recent.length;
  $("recent").querySelector("ul").replaceChildren(...recent.map(({ all, search: words }) => make("li", {},
    make("button", {
      type: "button", className: "link",
      onclick() {
        fill(all, words);
        search();
      },
    }, all.map(short).join(", ") + (words ? `, "${words}"` : "")))));
}

$("forget").addEventListener("click", () => { remember("recent", []); drawWelcome(); });
$("welcome").addEventListener("click", ({ target }) => {
  if (!target.dataset.address) return;
  fill([target.dataset.address], "");
  search();
});

function translate(name) {
  setLanguage(name);
  drawWelcome();
  drawForm();
  show();
}
$("languages").addEventListener("click", ({ target }) => target.lang && translate(target.lang));

if (matchMedia("(max-width: 1000px)").matches) $("filters").open = false;
translate();
$("address").focus();

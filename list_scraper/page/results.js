/*
 * What was found: filtered, sorted, and shown as a grid or as a table.
 * Texts come from any site: they are only ever added as text, never as HTML.
 */

import { sameProducts } from "./same.js";
import { $, date, digitsOf, isFrench, isWord, listOf, make, many, money, number, plain, recall, remember, say } from "./tools.js";

const KNOWN = ["site", "section", "image", "title", "price", "amount", "currency", "rating", "url", "details"];
const AT_ONCE = 200;   // lines drawn before the reader goes further down
const FEW = 6;         // values of a filter that are always shown
const CURRENCIES = ["EUR", "USD", "GBP", "TND", "DZD", "MAD", "EGP", "SAR", "AED", "QAR", "CHF", "CAD", "TRY", "INR", "CNY", "JPY",
  "KRW", "BRL", "MXN", "RUB", "PLN", "SEK"];

let lines = [];             // {site, host, item, off}: host is where it was read, and off when it does not match what is looked for
let visible = [];           // those that pass the filters, in the order of the screen
let drawn = AT_ONCE;
let elsewhere = new Map();  // line -> the same product on the other sites
let texts = new WeakMap();  // line -> its words, to search in them
let pictures = new WeakMap();
const picked = new Set();
let lastPicked = null;

const none = () => ({ find: "", low: null, high: null, rated: 0, offTopic: false, choices: new Map(), opened: new Set() });
let wanted = none();
let sort = "", view = null;
let currency = recall("currency") ?? "", rates = null;
let told = { changed() {}, async rates() {} };

export function start(listeners) {
  told = listeners;
  if (currency) loadRates();
}

export function setLines(all) {
  const sites = new Set(all.map(line => line.site));
  if (all.length < lines.length || [...picked].some(line => !sites.has(line.site))) picked.clear();
  lines = all;
  elsewhere = new Set(all.map(line => line.host)).size > 1 ? sameProducts(lines) : new Map();
  show();
}

/** Another search: the filters of the last one mean nothing for it */
export function forget() {
  wanted = none();
  [sort, view, drawn] = ["", null, AT_ONCE];
  picked.clear();
  for (const id of ["find", "low", "high"]) $(id).value = "";
  $("rated").value = "0";
}

// --------------------------------------------------------------- what is known

const isEmpty = value => value === null || value === undefined || value === "" || value === "N/A";
/** Whether each line must say where it is from: several sites, or another one than the one that was asked for */
const saysSite = () => new Set(lines.map(line => line.host)).size > 1 || lines.some(line => line.site.isElsewhere);

function toNumber(value) {
  if (typeof value === "number") return value;
  const text = value.replace(/[\s'’]/g, "");
  const found = /^[^\d+\-−]{0,3}([+\-−]?[\d.,]*\d)\D{0,4}$/.exec(text)?.[1].replace("−", "-");
  if (!found) return NaN;
  if (/^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$/.test(found)) return Number(found.replaceAll(",", ""));
  if (/^[+-]?\d{1,3}(\.\d{3}){2,}$|^[+-]?\d{1,3}(\.\d{3})+,\d+$/.test(found)) {
    return Number(found.replaceAll(".", "").replace(",", "."));
  }
  return Number(found.replace(",", "."));
}

/** 25/12/2026 becomes 2026-12-25, which can be sorted */
function toDate(value) {
  const found = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b(.*)$/.exec(value);
  if (!found) return value;
  const [, one, two, year, rest] = found;
  const [day, month] = Number(two) > 12 ? [two, one] : [one, two];
  return `${year}-${month.padStart(2, "0")}-${day.padStart(2, "0")}${rest}`;
}

/** An amount in the currency that was chosen, or null when it cannot be told */
function converted(amount, from) {
  if (isEmpty(amount)) return null;
  if (!currency || !rates || from === currency) return amount;
  return rates.rates[from] && rates.rates[currency] ? amount / rates.rates[from] * rates.rates[currency] : null;
}

const amountOf = ({ item }) => converted(item.amount, item.currency);

/** As it is written on the site, with its currency */
function writtenPrice({ item }) {
  if (isEmpty(item.price)) return "";
  // "399.95 EUR" was written for machines
  const isRaw = /^[\d\s.,'’]+$|^\d+(\.\d+)? [A-Z]{3}$/.test(item.price);
  return isRaw && item.currency && !isEmpty(item.amount) ? money(item.amount, item.currency) : item.price;
}

function valueOf(line, name) {
  if (name === "site") return line.host;
  if (name === "price") return writtenPrice(line);
  return line.item[name] ?? line.item.features?.[name];
}

const UNITS = { GB: "Go", TB: "To", room: "pièce", rooms: "pièces", bedroom: "chambre", bedrooms: "chambres" };

/** What the program writes in the same way for every site, as the reader would write it: 1.5 TB is 1,5 To */
const inWords = value => value.replace(/^(\d+(?:\.\d+)?)("| (?:GB|TB|(?:bed)?rooms?|km|miles|m²|sq ft))$/, (_, amount, unit) =>
  `${number(Number(amount), 2)}${isFrench() ? unit.replace(/\w+/, word => UNITS[word] ?? word) : unit}`);

/** What is better chosen by range than one by one */
const RANGES = { surface: [50, 75, 100, 150, 200, 300, 500, 1000], distance: [20000, 50000, 100000, 150000, 200000] };

/** 120 m² is in "100 150 m²" */
function rangeOf(value, steps) {
  const [amount, ...unit] = value.split(" "), after = steps.filter(step => step <= Number(amount)).length;
  return [steps[after - 1] ?? 0, steps[after] ?? "", ...unit].join(" ");
}

function rangeInWords(value) {
  const [low, high, ...unit] = value.split(" ");
  return say(high ? "between" : "beyond", { low: number(low), high: number(high), unit: unit.join(" ") });
}

const label = name => isWord(name) ? say(name) : name;

/** The names of what is known about the lines, in the order they were met */
function columns() {
  const met = new Set(), full = new Set();
  for (const { item } of lines) {
    for (const [name, value] of [...Object.entries(item), ...Object.entries(item.features ?? {})]) {
      if (["features", "was", "fresh"].includes(name)) continue;
      met.add(name);
      if (!isEmpty(value)) full.add(name);
    }
  }
  return [...saysSite() ? ["site"] : [], ...[...met].filter(name => full.has(name))];
}

function isNumeric(name) {
  const known = lines.map(line => valueOf(line, name)).filter(value => !isEmpty(value));
  return known.filter(value => !Number.isNaN(toNumber(value))).length > 0.8 * known.length;
}

// --------------------------------------------------------------------- filters

/** These two groups are ours: their values are words of the page */
const isSaid = group => group === "changes" || group === "compare";

/** The values of a line in a group of boxes to tick */
function valuesIn(line, group) {
  if (group === "changes") {
    return [line.item.fresh ? "fresh" : "", line.item.was > line.item.amount ? "cheaper" : ""].filter(Boolean);
  }
  if (group === "compare") return elsewhere.has(line) ? ["several"] : [];
  const value = valueOf(line, group);
  if (isEmpty(value)) return [];
  return [RANGES[group] ? rangeOf(value, RANGES[group]) : String(value)];
}

function groups() {
  const features = [...new Set(lines.flatMap(({ item }) => Object.keys(item.features ?? {})))];
  const own = columns().filter(name => !KNOWN.includes(name) && !features.includes(name));
  const useful = name => {
    const values = new Set(), count = lines.filter(line => valuesIn(line, name).map(one => values.add(one)).length).length;
    return values.size > 1 && count >= 0.25 * lines.length && (!own.includes(name) || values.size <= 12 && 3 * values.size < count);
  };
  const said = ["compare", "changes"].filter(group => lines.some(line => valuesIn(line, group).length));
  return [...said, ...["site", "section", ...features, ...own].filter(useful)];
}

function passes(line, except) {
  const { item } = line;
  if (line.off && !wanted.offTopic) return false;
  if (wanted.find) {
    if (!texts.has(line)) {
      const all = [line.host, ...Object.values(item), ...Object.values(item.features ?? {})];
      texts.set(line, plain(all.filter(value => typeof value === "string" && value !== "N/A").join(" ")));
    }
    if (!plain(wanted.find).split(/\s+/).every(word => texts.get(line).includes(word))) return false;
  }
  if (wanted.low !== null || wanted.high !== null) {
    const amount = amountOf(line);
    if (amount === null || wanted.low !== null && amount < wanted.low || wanted.high !== null && amount > wanted.high) return false;
  }
  if (wanted.rated && !(Number(item.rating) >= wanted.rated)) return false;
  for (const [group, values] of wanted.choices) {
    if (group !== except && values.size && !valuesIn(line, group).some(value => values.has(value))) return false;
  }
  return true;
}

function drawFilters() {
  const priced = lines.filter(line => amountOf(line) !== null);
  $("range").hidden = priced.length < 2 && wanted.low === null && wanted.high === null;
  const amounts = priced.filter(line => !line.off || wanted.offTopic).map(amountOf);
  $("low").placeholder = amounts.length ? number(Math.floor(Math.min(...amounts))) : "";
  $("high").placeholder = amounts.length ? number(Math.ceil(Math.max(...amounts))) : "";
  $("low").setAttribute("aria-label", `${say("price")}, min.`);
  $("high").setAttribute("aria-label", `${say("price")}, max.`);
  const written = new Set(priced.map(({ item }) => item.currency).filter(Boolean));
  $("unit").textContent = currency && rates ? currency : written.size === 1 ? [...written][0] : "";

  $("ratings").hidden = !wanted.rated && lines.filter(({ item }) => !isEmpty(item.rating)).length < 3;
  for (const option of $("rated").options) {
    if (Number(option.value)) option.textContent = say("andMore", { n: number(Number(option.value), 1) });
  }

  const active = document.activeElement?.closest("#choices") && document.activeElement.dataset.key;
  const words = new Intl.Collator(undefined, { numeric: true });
  $("choices").replaceChildren(...groups().map(group => {
    const counts = new Map(), ticked = wanted.choices.get(group) ?? new Set();
    for (const value of ticked) counts.set(value, 0);
    for (const line of lines) {
      if (passes(line, group)) for (const value of valuesIn(line, group)) counts.set(value, (counts.get(value) ?? 0) + 1);
    }
    let values = [...counts].sort(([a, m], [b, n]) => ticked.has(b) - ticked.has(a) || n - m || words.compare(a, b));
    const all = values.length;
    if (!wanted.opened.has(group)) values = values.slice(0, Math.max(FEW, ticked.size));
    values.sort(([a], [b]) => isSaid(group) ? 0 : words.compare(a, b));
    const more = make("button", { type: "button", className: "link", hidden: all <= FEW },
      say(wanted.opened.has(group) ? "showLess" : "showAll", { n: number(all) }));
    more.dataset.key = more.dataset.group = group;
    return make("fieldset", {}, make("legend", {}, label(group)), ...values.map(([value, count]) => {
      const box = make("input", { type: "checkbox", checked: ticked.has(value) });
      Object.assign(box.dataset, { group, value, key: `${group} ${value}` });
      const text = isSaid(group) ? say(value) : RANGES[group] ? rangeInWords(value) : inWords(value);
      return make("label", {}, box, text, make("span", {}, number(count)));
    }), more);
  }));
  if (active) document.querySelector(`#choices [data-key="${CSS.escape(active)}"]`)?.focus();
  $("clear").hidden = !(wanted.find || wanted.low !== null || wanted.high !== null || wanted.rated
    || [...wanted.choices.values()].some(values => values.size));
}

$("choices").addEventListener("change", ({ target }) => {
  const { group, value } = target.dataset;
  const values = wanted.choices.get(group) ?? new Set();
  if (target.checked) values.add(value);
  else values.delete(value);
  wanted.choices.set(group, values);
  again();
});
$("choices").addEventListener("click", ({ target }) => {
  if (target.tagName !== "BUTTON") return;
  const { group } = target.dataset;
  if (!wanted.opened.delete(group)) wanted.opened.add(group);
  drawFilters();
});
$("find").addEventListener("input", () => { wanted.find = $("find").value.trim(); again(); });
$("rated").addEventListener("change", () => { wanted.rated = Number($("rated").value); again(); });
for (const id of ["low", "high"]) {
  $(id).addEventListener("input", () => {
    const value = toNumber($(id).value);
    wanted[id] = $(id).value.trim() === "" || Number.isNaN(value) ? null : value;
    again();
  });
}
$("clear").addEventListener("click", () => {
  const { offTopic, opened } = wanted;
  const kept = [sort, view];
  forget();
  Object.assign(wanted, { offTopic, opened });
  [sort, view] = kept;
  show();
});

// ----------------------------------------------------------------------- order

function sorted(some) {
  if (!sort) return some;
  const [, name, way] = /^(.*) (up|down)$/.exec(sort);
  const numbers = name === "price" || isNumeric(name);
  const words = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
  const keys = new Map(some.map(line => {
    const value = name === "price" ? amountOf(line) : valueOf(line, name);
    const key = isEmpty(value) ? null : numbers ? toNumber(value) : toDate(String(value));
    return [line, Number.isNaN(key) ? null : key];
  }));
  return [...some].sort((one, other) => {
    const [a, b] = [keys.get(one), keys.get(other)];
    if (a === null || b === null) return (a === null) - (b === null);  // the unknown ones last, both ways
    return (numbers ? a - b : words.compare(a, b)) * (way === "down" ? -1 : 1);
  });
}

function drawToolbar(hidden) {
  $("total").textContent = visible.length === lines.length - hidden ? many(visible.length, "result")
    : `${number(visible.length)} / ${many(lines.length - hidden, "result")}`;

  const has = name => lines.filter(({ item }) => !isEmpty(item[name])).length > 1;
  const orders = ["", ...has("amount") ? ["price up", "price down"] : [], ...has("rating") ? ["rating down"] : [], "title up"];
  if (!orders.includes(sort)) orders.push(sort);
  $("sort").replaceChildren(...orders.map(order => make("option", { value: order },
    order ? isWord(order) ? say(order) : label(order.replace(/ (up|down)$/, "")) : say("asOnSite"))));
  $("sort").value = sort;

  const written = [...new Set(lines.map(({ item }) => item.currency).filter(Boolean))].sort();
  $("money").hidden = !written.length;
  $("currency").replaceChildren(make("option", { value: "" }, say("asWritten")),
    ...[...new Set([...written, ...CURRENCIES])].map(code => make("option", { value: code }, code)));
  $("currency").value = currency;

  for (const button of $("views").children) button.setAttribute("aria-pressed", button.dataset.view === view);
  const count = chosen().length;
  $("download").textContent = picked.size && count ? say("downloadPicked", { n: number(count) }) : say("download");
  for (const button of $("downloads").querySelectorAll("button")) button.disabled = !count;

  const notes = [];
  if (hidden || wanted.offTopic && lines.some(line => line.off)) {
    if (hidden) notes.push(say("aside", { results: many(hidden, "result") }), " ");
    notes.push(make("button", { type: "button", className: "link", onclick() { wanted.offTopic = !wanted.offTopic; show(); } },
      say(hidden ? "showAside" : "hideAside")), " ");
  }
  if (!currency && written.length > 1) notes.push(say("currencies", { list: listOf(written) }), " ");
  if (currency && rates && written.some(code => code !== currency)) notes.push(say("rates", { date: date(rates.date) }));
  $("notes").replaceChildren(...notes);
}

$("sort").addEventListener("change", () => { sort = $("sort").value; show(); });
$("views").addEventListener("click", ({ target }) => {
  if (target.dataset.view) view = target.dataset.view;
  show();
});
$("currency").addEventListener("change", async () => {
  currency = $("currency").value;
  remember("currency", currency);
  if (currency) await loadRates();
  // The two ends of the range were in the other currency
  for (const id of ["low", "high"]) $(id).value = "";
  [wanted.low, wanted.high] = [null, null];
  show();
});

async function loadRates() {
  rates ??= await told.rates();
  if (!rates) currency = "";
  show();
}

// ------------------------------------------------------------------- the lines

const safe = address => /^https?:\/\//i.test(address) ? address : "";

/** The same element each time: a picture is never asked for twice */
function picture(line) {
  if (!pictures.has(line)) {
    const image = make("img", { src: safe(line.item.image ?? ""), alt: "", loading: "lazy", decoding: "async",
      referrerPolicy: "no-referrer" });
    image.addEventListener("error", () => image.remove());
    pictures.set(line, image);
  }
  return pictures.get(line);
}
const hasPicture = line => Boolean(safe(line.item.image ?? ""));

function tickBox(line) {
  const box = make("input", { type: "checkbox", checked: picked.has(line) });
  box.setAttribute("aria-label", say("pick", { title: line.item.title }));
  return box;
}

function titleOf({ item }) {
  const url = safe(item.url ?? "");
  return url ? make("a", { href: url, target: "_blank", rel: "noopener noreferrer", dir: "auto", title: item.title }, item.title)
    : make("span", { dir: "auto" }, item.title);
}

/** Its price, in the chosen currency when there is one */
function priceIn(line) {
  const written = writtenPrice(line), amount = amountOf(line);
  if (!currency || !rates || line.item.currency === currency || amount === null) return [written];
  return [money(amount, currency), make("small", {}, ` (${written})`)];
}

/** What changed since the last time, and what the other sites ask for */
function remarks(line) {
  const { item } = line, all = [];
  if (item.fresh) all.push(make("span", { className: "new" }, say("isNew")));
  if (!isEmpty(item.was) && !isEmpty(item.amount) && item.was !== item.amount) {
    all.push(make("span", { className: item.was > item.amount ? "lower" : "higher" }, say("was", { price: money(item.was, item.currency) })));
  }
  const others = elsewhere.get(line) ?? [];
  if (others.length) {
    const mine = amountOf(line), prices = others.map(amountOf).filter(amount => amount !== null);
    const isComparable = new Set([line, ...others].map(one => one.item.currency)).size === 1 || currency && rates;
    if (isComparable && mine !== null && prices.length && prices.every(amount => mine < amount)) {
      all.push(make("span", { className: "best" }, say("best", { n: number(new Set(others.map(one => one.host)).size + 1) })));
    }
    for (const one of others.slice(0, 3)) {
      const text = say("elsewhere", { site: one.host, price: priceIn(one)[0] }), url = safe(one.item.url ?? "");
      all.push(url ? make("a", { className: "small", href: url, target: "_blank", rel: "noopener noreferrer" }, text)
        : make("span", { className: "small" }, text));
    }
  }
  return all;
}

function stars({ item }) {
  if (isEmpty(item.rating)) return "";
  const drawing = make("span", { className: "stars" });
  drawing.style.setProperty("--stars", Math.max(0, Math.min(5, Number(item.rating) || 0)));
  drawing.setAttribute("aria-hidden", "true");
  return make("span", {}, drawing, ` ${number(Number(item.rating), 2)}`);
}

function card(line) {
  const { item } = line, features = Object.values(item.features ?? {}).map(inWords);
  const image = make("div", { className: "image" });
  if (hasPicture(line)) image.append(picture(line));
  const details = isEmpty(item.details) ? "" : item.details;
  const box = make("article", { className: "card" }, tickBox(line), image, make("div", { className: "title" }, titleOf(line)),
    isEmpty(item.price) ? "" : make("div", { className: "price" }, ...priceIn(line)), ...remarks(line), stars(line),
    features.length > 1 ? make("div", { className: "features" }, features.join(", ")) : "",
    details ? make("div", { className: "text", dir: "auto", title: details }, details) : "",
    saysSite() ? make("div", { className: "small" }, line.host) : "");
  return own(box, line);
}

function own(element, line) {
  element.line = line;
  element.classList.toggle("picked", picked.has(line));
  return element;
}

function cell(line, name) {
  const value = valueOf(line, name), text = isEmpty(value) ? "" : inWords(String(value));
  const box = make("td", { className: KNOWN.includes(name) ? name : "", dir: "auto" });
  if (name === "image") {
    if (hasPicture(line)) box.append(picture(line));
  } else if (name === "title") {
    box.append(titleOf(line));
  } else if (name === "price") {
    box.append(...priceIn(line), ...remarks(line).flatMap(remark => [make("br"), remark]));
  } else if (name === "rating") {
    box.append(text && number(Number(text), 2));
  } else if (name === "details") {
    box.append(make("div", { title: text, dir: "auto" }, text));
  } else {
    box.append(text);
  }
  return box;
}

function tableOf(some) {
  const all = columns(), first = ["image", "title", "price", "rating", "site", "section"];
  const names = [...first.filter(name => all.includes(name)), ...all.filter(name => !KNOWN.includes(name)),
    ...all.filter(name => name === "details")];
  const figures = new Set(names.filter(name => !["title", "details", "image"].includes(name) && isNumeric(name)));
  const box = make("input", { type: "checkbox", title: say("pickAll") });
  box.setAttribute("aria-label", say("pickAll"));
  const kept = visible.filter(line => picked.has(line)).length;
  box.checked = kept > 0 && kept === visible.length;
  box.indeterminate = kept > 0 && kept < visible.length;

  const head = names.map(name => {
    const title = make("th", { scope: "col", className: figures.has(name) ? "figure" : "" });
    if (name === "image") return title;
    const way = sort === `${name} up` ? "up" : sort === `${name} down` ? "down" : "";
    const button = make("button", { type: "button" }, `${label(name)}${way ? way === "up" ? " ▲" : " ▼" : ""}`);
    button.dataset.sort = name;
    if (way) title.setAttribute("aria-sort", way === "up" ? "ascending" : "descending");
    title.append(button);
    return title;
  });
  const rows = some.map(line => own(make("tr", {}, make("td", {}, tickBox(line)), ...names.map(name => {
    const one = cell(line, name);
    one.classList.toggle("figure", figures.has(name));
    return one;
  })), line));
  return make("div", { className: "scroll" }, make("table", {}, make("thead", {}, make("tr", {}, make("th", {}, box), ...head)),
    make("tbody", {}, ...rows)));
}

function drawList() {
  const some = visible.slice(0, drawn);
  if (!visible.length) return $("list").replaceChildren(make("p", { className: "empty" }, lines.length ? say("noMatch") : ""));
  $("list").replaceChildren(view === "table" ? tableOf(some)
    : make("div", { className: some.some(hasPicture) ? "grid" : "grid plain" }, ...some.map(card)));
}

export function show() {
  const hidden = wanted.offTopic ? 0 : lines.filter(line => line.off).length;
  visible = sorted(lines.filter(line => passes(line)));
  view ??= lines.length ? 2.5 * lines.filter(hasPicture).length > lines.length ? "grid" : "table" : null;
  drawFilters();
  drawToolbar(hidden);
  drawList();
  told.changed();
}

/** The same, from the top of the list: the filters have changed */
function again() {
  drawn = AT_ONCE;
  show();
}

new IntersectionObserver(([{ isIntersecting }]) => {
  if (!isIntersecting || drawn >= visible.length) return;
  drawn += AT_ONCE;
  drawList();
}, { rootMargin: "1200px" }).observe($("next"));

$("list").addEventListener("click", event => {
  const { target } = event, name = target.dataset.sort;
  if (name) {
    // First click, second click, then back to the order of the site
    sort = sort === `${name} up` ? `${name} down` : sort === `${name} down` ? "" : `${name} up`;
    show();
    $("list").querySelector(`[data-sort="${CSS.escape(name)}"]`)?.focus();
    return;
  }
  if (target.type !== "checkbox") return;
  const { line } = target.closest(".card, tr");
  const pick = (one, isPicked) => isPicked ? picked.add(one) : picked.delete(one);
  if (!line) {
    visible.forEach(one => pick(one, target.checked));
  } else if (event.shiftKey && visible.includes(lastPicked)) {
    const [from, to] = [visible.indexOf(lastPicked), visible.indexOf(line)].sort((a, b) => a - b);
    visible.slice(from, to + 1).forEach(one => pick(one, target.checked));
  } else {
    pick(line, target.checked);
  }
  lastPicked = line;
  for (const element of $("list").querySelectorAll(".card, tbody tr")) {
    element.classList.toggle("picked", picked.has(element.line));
    element.querySelector("input").checked = picked.has(element.line);
  }
  const all = $("list").querySelector("thead input"), kept = visible.filter(one => picked.has(one)).length;
  if (all) Object.assign(all, { checked: kept > 0 && kept === visible.length, indeterminate: kept > 0 && kept < visible.length });
  drawToolbar(wanted.offTopic ? 0 : lines.filter(one => one.off).length);
});

// ---------------------------------------------------------------------- saving

/** What is ticked, or else all that is shown */
function chosen() {
  const some = visible.filter(line => picked.has(line));
  return some.length ? some : visible;
}

/** What to save, as {columns: [[name, title]], rows: [[value]]} */
export function toSave() {
  const names = columns().filter(name => name !== "features");
  const rows = chosen().map(line => names.map(name => {
    const value = name === "price" ? line.item.price : valueOf(line, name);
    return isEmpty(value) ? null : value;
  }));
  if (currency && rates) {
    names.splice(names.indexOf("amount") + 1, 0, `amount ${currency}`);
    chosen().forEach((line, i) => {
      const amount = amountOf(line);
      rows[i].splice(names.indexOf("amount") + 1, 0, amount === null ? null : Number(amount.toFixed(digitsOf(currency))));
    });
  }
  return { columns: names.map(name => [name, name.startsWith("amount ") ? `${say("amount")} (${currency})` : label(name)]), rows };
}

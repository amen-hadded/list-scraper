/* Small things used everywhere on the page */

import { WORDS } from "./words.js";

export const $ = id => document.getElementById(id);

/** What the browser remembers from one visit to the next, if it agrees to */
export function recall(name) {
  try {
    return JSON.parse(localStorage.getItem(`list-scraper ${name}`));
  } catch {
    return null;
  }
}

export function remember(name, value) {
  try {
    localStorage.setItem(`list-scraper ${name}`, JSON.stringify(value));
  } catch { /* private window, or no space left */ }
}

let language = WORDS[recall("language")] ? recall("language") : "en";

export const isFrench = () => language === "fr";

/** A sentence in the current language, with its {holes} filled. Brackets with nothing to say are left out: "(error {detail})" */
export function say(key, values = {}) {
  return (WORDS[language][key] ?? key).replace(/ \([^()]*\{(\w+)\}\)/g, (all, name) => values[name] === "" ? "" : all)
    .replace(/\{(\w+)\}/g, (_, name) => values[name] ?? "");
}

export const isWord = key => key in WORDS[language];

export const number = (value, digits = 0) => new Intl.NumberFormat(language, { maximumFractionDigits: digits }).format(value);

/** 2899 and "TND": "2 899,000 TND" */
export function money(amount, currency) {
  try {
    return new Intl.NumberFormat(language, { style: "currency", currency }).format(amount);
  } catch {
    return `${number(amount, 3)} ${currency ?? ""}`.trim();
  }
}

/** How many decimals the amounts of a currency have: 2 for EUR, 3 for TND, none for JPY */
export const digitsOf = currency =>
  new Intl.NumberFormat("en", { style: "currency", currency }).resolvedOptions().maximumFractionDigits;

export const date = value => new Intl.DateTimeFormat(language, { dateStyle: "long" }).format(new Date(value));

/** "EUR, USD and TND" */
export const listOf = names => new Intl.ListFormat(language).format(names);

/** "1 result", "2 results" */
export function many(count, key) {
  const [one, more] = WORDS[language][key];
  return `${number(count)} ${new Intl.PluralRules(language).select(count) === "one" ? one : more}`;
}

/** Writes the page in a language */
export function setLanguage(name = language) {
  language = name;
  remember("language", name);
  document.documentElement.lang = name;
  for (const element of document.querySelectorAll("[data-word]")) element.textContent = say(element.dataset.word);
  for (const element of document.querySelectorAll("[data-hint]")) element.placeholder = say(element.dataset.hint);
  for (const button of $("languages").children) button.setAttribute("aria-pressed", button.lang === name);
}

export function make(tag, options = {}, ...children) {
  const element = Object.assign(document.createElement(tag), options);
  element.append(...children.filter(child => child !== null && child !== ""));
  return element;
}

/** Small letters without accents, to compare words */
export const plain = text => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

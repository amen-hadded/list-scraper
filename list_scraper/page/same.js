/*
 * The same product, on several sites.
 *
 * Two titles never say it in the same words. What does not change is the
 * reference of the maker ("82XW009SFG"), or else nearly all the words, with the
 * very same numbers.
 */

import { plain } from "./tools.js";

const ALIKE = 0.75;  // share of the words that two titles must have in common

/** "16Go", "RTX4060", "144Hz", "13420H": they describe a product, but do not name it */
const FEATURE = new RegExp([
  /^\d+([.,]\d+)?(go|gb|to|tb|mo|mb|hz|khz|mhz|ghz|w|wh|mah|mp|px|mm|cm|kg|g|l|ml|cl|v|a|m2|km|p|k|c|t|pouces?|inch|in)$/,
  /^(ddr|lpddr|gddr|wifi|usb|hdmi|ssd|ram|rtx|gtx|rx|mx|win|windows|ultra|core|ryzen|wuxga|full|gen|ip)[\d.]*\w{0,3}$/,
  /^(i[3579]|r[3579])?\d{4,5}(h|hx|hs|hk|u|p|k|kf|ks|f|x|xt|x3d|v|t|g\d)$/, /^\d+x\d+$/, /^\d+(st|nd|rd|th|gen|eme|e)$/,
].map(({ source }) => source).join("|"));

const wordsOf = title => plain(title).split(/[^\p{L}\p{N}.,+-]+/u).map(word => word.replace(/^[.,+-]+|[.,-]+$/g, "")).filter(Boolean);

/** References: letters and digits together, long enough to be the only ones of their kind */
const referencesOf = words => words.flatMap(word => word.split("-"))
  .filter(word => word.length >= 6 && /^[a-z0-9]+$/.test(word) && /[a-z]/.test(word) && /\d/.test(word) && !FEATURE.test(word));

/** "16 Go", "1 TB": the same model is sold with several of them */
const sizesOf = title => [...plain(title).matchAll(/(\d+)\s?(go|gb|to|tb)\b/g)].map(([, size, unit]) => size + unit[0]);

/** What the texts of both say, and that is different: another brand, another memory... */
const isOther = (one, other) => ["brand", "processor", "graphics", "memory", "storage", "screen"].some(name => {
  const [mine, its] = [one, other].map(({ line }) => line.item.features?.[name]);
  return mine && its && mine !== its;
});

/** Each one says something that the other does not */
const isAgainst = (one, other) => [...one].some(name => !other.has(name)) && [...other].some(name => !one.has(name));

/** For each line, those of the other sites that are the same product, the cheapest first */
export function sameProducts(lines) {
  const described = lines.map(line => {
    const words = wordsOf(line.item.title);
    return { line, words: new Set(words), references: new Set(referencesOf(words)), sizes: new Set(sizesOf(line.item.title)),
      numbers: words.filter(word => /\d/.test(word)).sort().join(" ") };
  });

  const together = new Map();  // a reference, or numbers -> those that have it
  const put = (key, one) => together.has(key) ? together.get(key).push(one) : together.set(key, [one]);
  for (const one of described) {
    for (const reference of one.references) put(reference, one);
    if (one.numbers) put(`numbers ${one.numbers}`, one);
  }

  const isSame = (one, other, key) => {
    if (one.line.host === other.line.host || isOther(one, other)) return false;
    if (isAgainst(one.references, other.references) || isAgainst(one.sizes, other.sizes)) return false;
    if (one.references.has(key)) return true;
    const common = [...one.words].filter(word => other.words.has(word)).length;
    return common >= ALIKE * Math.max(one.words.size, other.words.size);
  };
  const found = new Map();
  for (const [key, group] of together) {
    if (group.length > 60) continue;  // what so many have in common names none of them
    group.forEach((one, i) => group.slice(i + 1).filter(other => isSame(one, other, key)).forEach(other => {
      for (const [a, b] of [[one.line, other.line], [other.line, one.line]]) {
        if (!found.has(a)) found.set(a, new Set());
        found.get(a).add(b);
      }
    }));
  }
  const price = line => line.item.amount ?? Infinity;
  return new Map([...found].map(([line, others]) => [line, [...others].sort((a, b) => price(a) - price(b))]));
}

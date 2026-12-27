# list-scraper

**The page shows a list: products, prices, ads, articles, rankings. You want it in a table.**

Type the address of a site, and what you look for. The program finds the list, reads it with its pictures, prices and ratings, and hands it to you to filter, to compare and to save. There is no reading rule to write, whatever the site.

[![MIT licence](https://img.shields.io/badge/licence-MIT-0b57a4)](#licence)
[![Python 3.8 or later](https://img.shields.io/badge/python-3.8_or_later-0b57a4)](#try-it)
[![The page speaks English and French](https://img.shields.io/badge/page-English%2C_Fran%C3%A7ais-0b57a4)](#in-a-window)

![The window: the address and the words at the top, filters on the left, and the results as a grid of pictures with their prices](docs/window.webp)

| | |
|---:|:---|
| **0** | reading rule written for a given site |
| **3,314&nbsp;of&nbsp;3,314** | titles read on 62 saved pages: shops, ads, recipes, films, rankings, tables, from many countries and in many writings |

<sub>The program was corrected on these same 62 pages, so expect less on a new one. On the last 23, before any correction, 8 pages were read without a mistake, with 94 % of the titles and 67 % of the prices.</sub>

## Try it

You need [Python](https://www.python.org/downloads/) 3.8 or later. On Windows, the [step by step guide](WINDOWS_GUIDE.md) starts from there.

```bash
git clone https://github.com/amen-hadded/list-scraper.git
cd list-scraper
python -m pip install .
list-scraper
```

If the command is not found, `python -m list_scraper` does the same. The automatic tests pass on Windows and Linux with Python 3.8 to 3.12, and on macOS with Python 3.9 to 3.12 (on a Mac with an Apple chip, 3.8 cannot install lxml). By hand, the project has only been tried on Windows 11.

## In a window

`list-scraper` alone opens a page in your browser. It is served by your computer, to your computer only.

- **Filter.** Price, rating, words, and what the titles say: brand, memory, storage, screen, year, area...
- **Compare several sites.** Their results share one table. The same product is recognized from one site to another, and the lowest price is shown.
- **Choose one currency.** The rates come from [exchangerate-api.com](https://www.exchangerate-api.com), once a day, and only if you ask for it.
- **See what changed.** Search again another day: new results and price changes are marked.
- **Save.** Excel, CSV, JSON, or a copy to paste in a spreadsheet. Tick some results to keep only these.
- **Use a page that is already open.** Select it all in your browser (Ctrl+A), copy it (Ctrl+C), and paste it in the window (Ctrl+V). A saved page works too.

The pictures come straight from the sites.

## When a site gives nothing

A small agent decides what to do next, without asking you anything: the words in the language of the site, fewer words, a category about them, the home page. Then it looks on other sites that let programs read them. These results always bear the name of the site they come from.

It is not a large language model, and it needs neither an account nor a key: rules, a list of words and sites ([knowledge.txt](list_scraper/knowledge.txt)), and a small text classifier trained for this project ([training](training/)) that tells a refusal, a sign-in page or "no result" from an ordinary page. On 30 saved pages of this kind it recognized all 30, with no false alarm on 80 ordinary pages; its settings were chosen with these same pages.

Some sites do not show their lists to programs. The window then asks you:

- **Open the site.** Its real page opens in Chrome or Edge. If the site asks you something, such as a "Continue" button, **you answer it**. The program never does it in your place, and hides nothing from the site. As soon as the list is on the screen, it is read and the window closes: one page each time you ask for one.
- **Look elsewhere.** The agent searches on other sites.

> **Your responsibility.** Opening such a site and taking its list is your decision. Check its conditions of use first: some forbid any automatic reading, even of a page that you opened yourself. What you read, and what you do with it (personal data, copyright), is your responsibility, and not that of the author.

## In a terminal

```bash
list-scraper https://books.toscrape.com/ --max 8 --max-price 30 --min-rating 4 --sort price -o books.csv
```

```
1  Sophie's World                                                                         £15.94  5
2  Set Me Free                                                                            £17.46  5
3  The Four Agreements: A Practical Guide to Personal Freedom                             £17.66  5
4  Shakespeare's Sonnets                                                                  £20.66  4
5  The Boys in the Boat: Nine Americans and Their Epic Quest for Gold at the 1936 Berli…  £22.60  4
6  #HigherSelfie: Wake Up Your Life. Free Your Soul. Find Your Tribe.                     £23.11  5
7  The Elephant Tree                                                                      £23.82  5
8  Chase Me (Paris Nights #2)                                                             £25.27  5

8 items saved in books.csv
```

| Option | What it does |
|:---|:---|
| `-n`, `--max N` | reads as many pages as needed for N items that match |
| `-p`, `--pages N` | reads N pages (1 by default) |
| `-s`, `--search WORDS` | uses the search box of the site first, and drops what is off topic |
| `--contains TEXT` | keeps the titles with this text |
| `--min-price`, `--max-price`, `--min-rating` | keep a range |
| `--sort` | `price`, `price-desc`, `rating` or `title` |
| `--list N` | reads the second list of the page, the third... |
| `--card CSS` | gives the selector of one entry, when the automatic choice is wrong |
| `--stay` | never reads another site when this one gives nothing |
| `--open` | opens the site in a window, where you answer what it asks |
| `--no-open` | without an address: does not open the window by itself |
| `-o`, `--output FILE` | a `.csv`, `.xlsx` or `.json` file (`results.csv` by default) |
| `--menu` | asks everything step by step, Amazon search included |

Several addresses can be given at once: different sites are read at the same time, one site is never asked twice at once.

## In Python

```python
from list_scraper import ListScraper, save_csv

scraper = ListScraper()
books = scraper.scrape("https://books.toscrape.com/", max_results=40, filters={"max_price": 30})
print(books[0]["title"], books[0]["amount"], scraper.ending)
save_csv(books, "books.csv")
```

Each item has a `title`, a `price` as it is written, an `amount` (the price as a number), a `rating`, a `url`, an `image` and `details`. A table keeps its own columns too. `Agent` is used in the same way, and looks elsewhere when a site gives nothing. More in the [examples](examples/).

## How it finds the list

1. The page is simply downloaded. A list is something that repeats: the program groups the blocks that sit at the same place, and marks each group by what its blocks hold, such as a price, a picture, a rating, a link or a title. Menus, footers and sliding banners are put aside.
2. The best groups are really read, then compared. A price crossed out, a delivery fee or "16 GB" is not taken for the price. `1 299,99 €`, `$1,299.99` and `1 299,000 DT` are understood.
3. What the site publishes for search engines (JSON-LD) fills the gaps.
4. The next page is found by its link, its number or its arrow, and the list is looked for at the same place, until nothing new comes.
5. When the scripts of the page draw its list, it is read in the data they carry, or at the address where they get it.

## What it respects

- The `robots.txt` of each site is followed, with its wildcards and its delays ([RFC 9309](https://www.rfc-editor.org/rfc/rfc9309)).
- One request at a time to a site, its pages at least one second apart, and slower if the site is slow.
- It says its name, `list-scraper`. It does not log in, and does not answer the checks of the sites. After a refusal, it stops asking.

## What it keeps

Everything stays on your computer, in `%LOCALAPPDATA%\list-scraper` on Windows, `~/Library/Application Support/list-scraper` on macOS, `~/.local/share/list-scraper` elsewhere: past prices, exchange rates, what the agent has learnt, and the browser profile of the window (`browser`, over 100 MB, with the sign-ins you made there). Delete this folder to forget it all.

When the agent looks elsewhere, your words are sent to these other sites, as any search would be.

## Limits

- Many large shops do not let programs in. The agent knows few open shops in some countries, and none in the United States.
- The window of a site has been tried on an imitation of a "Continue" page, not on every site that has one.
- What is drawn in a picture is not read.
- In the terminal, prices in several currencies are compared as plain numbers.

## Amazon search

This is where the project started, and it works in another way: it drives Chrome with Selenium, presents itself as an ordinary browser, and waits 2 to 5 seconds between pages. The rules above do not apply to it. Check the conditions of use of Amazon first. Since version 2, it has only been checked on saved pages.

```bash
python -m pip install ".[amazon]"
list-scraper --menu
```

Choose 2, then a country: France, Germany, Italy, Spain, United Kingdom, United States, Canada, Brazil, Japan, India, Australia, Sweden, Netherlands, Belgium or Poland. From Python, see [example 4](examples/example_4_amazon.py).

## Tests

```bash
python -m pip install pytest
python -m pytest
```

They need neither the internet nor a browser. To help, read [CONTRIBUTING.md](CONTRIBUTING.md).

## Versions

- **2.0.0** (December 2026): any site, the window, the agent, and a new name (it was `scrapperAmazon`)
- **1.0.0** (2026): Amazon search in 15 countries

## Licence

[MIT](LICENSE). Made by Amen Allah Hadded. A question, a page it reads badly? Open an [issue](https://github.com/amen-hadded/list-scraper/issues), or write to haddedamenallah6@gmail.com.

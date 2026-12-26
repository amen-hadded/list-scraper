# Contributing

Thank you for your help. Two kinds of help are the most useful.

## A page that is badly read

Open an [issue](https://github.com/amen-hadded/list-scraper/issues) with:

- the address of the page;
- what you expected: the number of entries, the title and the price of the first one;
- what you got: the first lines of the file, or the message of the program;
- your system, and what `list-scraper --version` says.

## A change in the code

```bash
git clone https://github.com/amen-hadded/list-scraper.git
cd list-scraper
python -m pip install -e ".[dev,amazon]"
python -m pytest
```

- **No reading rule for a given site.** A change must make the program understand more pages, not one page. Only `knowledge.txt` names sites: where to look, never how to read.
- **What the program respects is not negotiable:** `robots.txt`, the pace of the site, and its refusals. The program never answers a check in place of a person, and never hides what it is.
- **A test with each correction:** the smallest page that shows the problem, written in the test itself. The tests use neither the internet nor a browser.
- Python 3.8 must be able to run it. PEP 8, lines of 120 characters at most, and a docstring where the name does not say it all.
- Commit messages in the present tense and in the imperative ("Read prices with three decimals"), 72 characters at most on the first line.

| File | What it does |
| --- | --- |
| `extract.py` | finds the list in the page and reads its entries |
| `values.py` | reads prices and ratings, whatever the country |
| `navigate.py` | finds the next page and the search box |
| `robots.py` | reads the `robots.txt` of a site |
| `scraper.py` | goes from page to page, at the pace of the site |
| `embedded.py`, `items.py` | reads the data that the scripts of a page carry, and compares lists |
| `guards.py`, `kinds.py`, `kinds.json` | recognize checks, sign-in pages, refusals and "no result" |
| `agent.py`, `knowledge.txt` | decides what to do when a site gives nothing |
| `popup.py` | shows a site to the person, and reads what is on the screen |
| `features.py`, `history.py`, `rates.py` | brand and memory, price changes, currencies |
| `files.py`, `saved.py` | writes files, and reads saved pages |
| `training/` | trains the model of `kinds.json` |
| `server.py`, `page/` | the window |
| `filters.py` | filters and sorts |
| `cli.py`, `menu.py` | the command, and its menus |
| `amazon.py` | the Amazon search |

The window has no dependency and nothing to build: edit the files of `list_scraper/page/`, then load the page again. Each sentence it shows is in `words.js`, in English and in French.

## A new version

Change `VERSION` in `list_scraper/scraper.py` and the list of versions in the README, then tag the commit: `git tag v2.0.0`.

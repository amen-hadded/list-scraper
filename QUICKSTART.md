# Quick start

You need [Python](https://www.python.org/downloads/) 3.8 or later.

```bash
git clone https://github.com/amen-hadded/list-scraper.git
cd list-scraper
python -m pip install .
```

## In a window

```bash
list-scraper
```

A page opens in your browser. Type the address of a site and what you look for, press "Search", then download the results.

If the command is not found, use `python -m list_scraper` instead: it does the same.

## In the terminal

```bash
list-scraper https://books.toscrape.com/ --max 60 --max-price 30 -o books.csv
```

Everything else is in the [README](README.md), or in `list-scraper --help`.

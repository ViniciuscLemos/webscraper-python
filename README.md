# Book Web Scraper

![Tests](https://github.com/ViniciuscLemos/webscraper-python/actions/workflows/tests.yml/badge.svg)

A Python scraper that collects books from [books.toscrape.com](https://books.toscrape.com), a site made exactly for practicing scraping. It grabs the title, price, rating, availability, category and cover, saves the data and shows a summary at the end.

I used requests and BeautifulSoup. The data can go to PostgreSQL or just to a CSV/JSON file.

## Running

```bash
python -m venv .venv
.venv\Scripts\activate        # on Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
```

Without a database, saving to CSV:

```bash
python main.py --no-db
```

With PostgreSQL:

```bash
psql -U postgres -c "CREATE DATABASE scraper_db;"
cp .env.example .env    # put your Postgres password in it
python main.py
```

Some options:

```bash
python main.py --no-db --categories 2 --pages 1
python main.py --no-db --category Poetry --category Travel
python main.py --no-db --json output/books.json
python main.py --no-db --json output/books.json --compare output/books.json   # prices up or down, new and gone books since the last run
python main.py --no-db --html output/gallery.html
python main.py --no-db --md output/books.md                      # a Markdown table to paste in an issue or a note
python main.py --no-db --max-price 20 --min-stars 4 --in-stock   # only cheap, well rated and available
python main.py --no-db --min-price 40 --max-price 60             # a price range
python main.py --no-db --sort price                              # cheapest first in the CSV (or stars, title)
python main.py --no-db --sort stars --limit 10                   # only the 10 best rated
python main.py --no-db --category Poetry --title love            # only titles with "love" (case doesn't matter)
python main.py --no-db --budget 50                               # the best rated books in stock that fit in £50
python main.py --no-db --category Poetry --watch watch.txt     # says which books from your list are at your price
python main.py --no-db --read read.txt --budget 50             # the same, without the books you've already read
python main.py --no-db --category Poetry --min-stars 4 --details   # how many copies are left, plus the description
```

`--category` uses the name shown in the site's menu (case doesn't matter) and can be repeated. A name with a typo gets a suggestion (`Poetyr` -> did you mean Poetry?). Without it, the scraper takes the first categories in the menu. `python main.py --list-categories` prints all 50 names in columns and stops, so there's no need to open the site to find out if it's "Sci-Fi" or "Science Fiction" (it's the second).

The CSV is saved with a BOM, so you can open it straight in Excel without the £ turning into a weird character.

`--budget` answers "I have £50, what do I take?": it goes down from 5 stars, cheapest first inside each rating, and adds a book whenever it still fits, then says what's left. It's greedy, like a person in a shop, so it's not always the most stars per pound possible, but the list makes sense when you read it. It runs after the filters, so `--category Poetry --budget 30` stays in Poetry.

`--watch` takes a text file with the books you're waiting to get cheaper, one per line as `title | top price` (a piece of the title is enough, and `£20` or `20,00` both work). At the end it says which ones are at that price or below, how far above it the others are, and which ones didn't come up in the categories scraped. A line without a price just shows the current one, and `#` starts a comment:

```
# christmas
yeats | 20
Sapiens | 50
dune
```

The list is checked before the filters, so `--max-price 10` doesn't hide a book you're watching.

`--read` takes a text file with the books you've already read, one title per line, and leaves them out of the files, the report and `--budget`, which otherwise keeps suggesting the same 5-star book you finished last year. The part before a `:` or a `(` is enough, so `Sapiens` covers *Sapiens: A Brief History of Humankind*, but it has to be that whole part: a line with `It` only hides *It*. It doesn't touch `--watch`, since you asked for those by name.

The category pages only say "In stock". `--details` opens the page of each book to get how many copies are left and the description, adds both as columns in the CSV and JSON, shows the copies on the gallery cards (the description appears when you hover one) and ends with the books that have 3 copies or less. It's one more request per book, each one waiting the `--delay`, so it runs after the filters and `--limit` and only opens the books you kept. The database doesn't store these two.

Without the database, the report at the end also shows how many books got each star rating, as little bars in the terminal. With more than one category it also names one book to start with in each: the one in stock with the most stars, the cheapest on a tie (*Poetry ★★★★★ £15.42 The Collected Poems of W.B. Yeats*). A category where everything is sold out is left out of that list.

By default it waits 0.8s between pages so it doesn't overload the site (you can change it with `--delay`). If a request fails, it retries a few times before giving up.

## Sample output

Running `python main.py --no-db --category Poetry --category Travel --pages 1`:

![The scraper running in the terminal, with the report at the end](docs/screenshot.png)

## HTML gallery

`--html` saves a single page with every book as a card: cover, price, stars and whether it's in stock, grouped by category with the best rated first. The covers are linked from the site instead of downloaded, so the file stays small (but needs internet to show them). A box at the top filters the cards by title as you type, next to it you can order each category by rating, price or title and hide what's sold out. It also follows the system's dark mode.

![The HTML gallery with book covers, prices and star ratings](docs/gallery.png)

## Tests

```bash
python -m unittest discover -s tests
```

The tests use HTML written inside the test itself, so they don't hit the internet.

## Files

```
main.py             main flow and command line options
src/scraper.py      requests and HTML parsing
src/database.py     the PostgreSQL part
src/export.py       CSV, JSON, the HTML gallery and the summary
```

If you want to use the idea on another site, take a look at its `robots.txt` and terms of use first.

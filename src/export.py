"""Saves the books to CSV/JSON/HTML/Markdown and shows the summary when there's no database."""

import csv
import json
import os
import re
from collections import defaultdict
from dataclasses import fields
from html import escape
from statistics import mean

from src.scraper import Book


def shorten(text: str, size: int = 40) -> str:
    """Cuts long titles for the report, with … so it's clear something was cut."""
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def remove_duplicates(books: list[Book]) -> list[Book]:
    seen = set()
    unique = []
    for book in books:
        if book.url not in seen:
            seen.add(book.url)
            unique.append(book)
    return unique


def keep_matching(books: list[Book], max_price: float | None = None, min_stars: int | None = None,
                  in_stock: bool = False, title: str | None = None,
                  min_price: float | None = None) -> list[Book]:
    # casefold so "LOVE" also finds "Love" and the like
    word = title.strip().casefold() if title else None
    return [b for b in books
            if (max_price is None or b.price <= max_price)
            and (min_price is None or b.price >= min_price)
            and (min_stars is None or b.rating >= min_stars)
            and (not in_stock or b.available)
            and (not word or word in b.title.casefold())]


# how --sort orders the files: cheapest first, best rated first or by title
SORTS = {
    "price": lambda b: (b.price, b.title.casefold()),
    "stars": lambda b: (-b.rating, b.price, b.title.casefold()),
    "title": lambda b: b.title.casefold(),
}


def sort_books(books: list[Book], by: str | None) -> list[Book]:
    """The books in the --sort order; without it, the order they were scraped in."""
    return sorted(books, key=SORTS[by]) if by else list(books)


def _rows(books: list[Book]) -> tuple[list[str], list[dict]]:
    """Column names and rows for the files, with copies and description only if --details got them."""
    names = [c.name for c in fields(Book)]
    if not any(b.copies is not None or b.description for b in books):
        names = [n for n in names if n not in ("copies", "description")]
    return names, [{n: getattr(b, n) for n in names} for b in books]


def export_csv(books: list[Book], path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    # utf-8-sig adds the BOM, otherwise Excel shows the £ broken
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        names, rows = _rows(books)
        writer = csv.DictWriter(f, fieldnames=names)
        writer.writeheader()
        writer.writerows(rows)


def export_json(books: list[Book], path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(_rows(books)[1], f, ensure_ascii=False, indent=2)


def _md_cell(text: str) -> str:
    # a | in a title would start a new column, and a line break would end the table
    return " ".join(text.split()).replace("\\", "\\\\").replace("|", "\\|")


def export_markdown(books: list[Book], path: str) -> None:
    """A table to paste in a GitHub issue, a note or a README: each title links to the book."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    lines = ["| # | Title | Price | Stars | In stock | Category |",
             "|--:|---|--:|---|:-:|---|"]
    for i, b in enumerate(books, 1):
        title = _md_cell(b.title).replace("[", "\\[").replace("]", "\\]")
        stars = "★" * b.rating if b.rating else "?"
        lines.append(f"| {i} | [{title}]({b.url}) | £{b.price:.2f} | {stars} | {'yes' if b.available else 'no'} "
                     f"| {_md_cell(b.category)} |")
    if not books:
        lines = ["No books matched."]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def load_previous(path: str) -> list[dict] | None:
    """The books of a JSON saved by an earlier run (--json), or None when there's none yet."""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"{path} isn't a list of books")
    return [b for b in data if isinstance(b, dict) and "url" in b and "price" in b]


def compare(previous: list[dict], books: list[Book]) -> dict:
    """What changed since the earlier run: prices that went down or up, books that showed
    up and books that are gone. "Gone" only looks at the categories scraped now, so running
    with other --category than last time doesn't list a whole shelf as gone."""
    before = {b["url"]: b for b in previous}
    now = {b.url: b for b in books}
    categories = {b.category for b in books}
    changed = [(b, before[b.url]["price"]) for b in books
               if b.url in before and round(before[b.url]["price"] - b.price, 2) != 0]
    return {
        "cheaper": sorted(((b, old) for b, old in changed if b.price < old), key=lambda c: c[0].price - c[1]),
        "pricier": sorted(((b, old) for b, old in changed if b.price > old), key=lambda c: c[1] - c[0].price),
        "new": [b for b in books if b.url not in before],
        "gone": [b for url, b in before.items() if url not in now and b.get("category") in categories],
    }


def print_changes(changes: dict) -> None:
    print("\n  Since the last run:")
    if not any(changes.values()):
        print("    nothing changed")
        return
    for book, old in changes["cheaper"]:
        print(f"    ↓ £{old:.2f} → £{book.price:.2f}  {shorten(book.title)}")
    for book, old in changes["pricier"]:
        print(f"    ↑ £{old:.2f} → £{book.price:.2f}  {shorten(book.title)}")
    if changes["new"]:
        print(f"    {len(changes['new'])} new: " + ", ".join(shorten(b.title, 30) for b in changes["new"][:5])
              + (" ..." if len(changes["new"]) > 5 else ""))
    if changes["gone"]:
        print(f"    {len(changes['gone'])} gone: " + ", ".join(shorten(b.get("title", "?"), 30) for b in changes["gone"][:5])
              + (" ..." if len(changes["gone"]) > 5 else ""))


def print_report(books: list[Book]) -> None:
    print(f"\n{'='*50}")
    print("  REPORT OF THE SCRAPED BOOKS")
    print(f"{'='*50}")

    if not books:
        print("  No books scraped.")
        print(f"{'='*50}")
        return

    prices = [b.price for b in books]
    print(f"  Total books:     {len(books)}")
    print(f"  Average price:   £{mean(prices):.2f}")
    # the price alone made you search the CSV to find out which book it was
    cheapest = min(books, key=lambda b: b.price)
    priciest = max(books, key=lambda b: b.price)
    print(f"  Cheapest:        £{cheapest.price:.2f}  {shorten(cheapest.title, 32)}")
    print(f"  Most expensive:  £{priciest.price:.2f}  {shorten(priciest.title, 32)}")
    print(f"  In stock:        {sum(b.available for b in books)} of {len(books)}")

    # rating 0 means the scraper couldn't read the stars, so it stays out of the bars
    stars = {n: sum(b.rating == n for b in books) for n in range(5, 0, -1)}
    widest = max(stars.values()) or 1
    print("\n  Stars:")
    for n, count in stars.items():
        bar = "█" * round(20 * count / widest)
        print(f"  {'★' * n:>5} {count:>4} {bar}".rstrip())

    by_category = defaultdict(list)
    for book in books:
        by_category[book.category].append(book.price)

    print(f"\n  {'Category':<23} {'Books':>8} {'Avg Price':>12}")
    print(f"  {'-'*45}")
    for category, items in sorted(by_category.items(), key=lambda kv: -len(kv[1])):
        print(f"  {category:<23} {len(items):>8} {f'£{mean(items):.2f}':>12}")

    picks = best_by_category(books)
    if len(picks) > 1:
        # one book to start with in each category, so a reader doesn't have to dig in the CSV
        print("\n  Best pick in each category (in stock, most stars, then cheapest):")
        for category, b in picks.items():
            print(f"  {shorten(category, 20):<21} {'★' * b.rating:<5} £{b.price:>6.2f}  {shorten(b.title, 32)}")

    best = sorted((b for b in books if b.rating == 5), key=lambda b: b.price)[:5]
    if best:
        print("\n  Top 5 cheapest with 5 stars:")
        for i, b in enumerate(best, 1):
            print(f"  {i}. {'★'*b.rating} £{b.price:.2f} - {shorten(b.title)}")

    print(f"\n{'='*50}")


def almost_gone(books: list[Book], few: int = 3) -> list[Book]:
    """Books with at most `few` copies left, the scarcest first. Needs --details."""
    return sorted((b for b in books if b.available and b.copies is not None and b.copies <= few),
                  key=lambda b: (b.copies, *SORTS["stars"](b)))


def print_almost_gone(books: list[Book]) -> None:
    if not any(b.copies is not None for b in books):
        return
    scarce = almost_gone(books)
    print("\n  Almost gone (3 copies or less):")
    if not scarce:
        print("  none, every book has more than that.")
    for b in scarce[:10]:
        print(f"  {b.copies} left  {'★' * b.rating:<5} £{b.price:>6.2f}  {shorten(b.title)}")
    if len(scarce) > 10:
        print(f"  and {len(scarce) - 10} more")


def best_by_category(books: list[Book]) -> dict[str, Book]:
    """For each category, the in-stock book with the most stars, the cheapest one on a tie.

    Categories with nothing in stock are left out, since there's nothing to buy there.
    The order follows the categories as they were scraped.
    """
    picks: dict[str, Book] = {}
    for book in books:
        if not book.available:
            continue
        current = picks.get(book.category)
        if current is None or SORTS["stars"](book) < SORTS["stars"](current):
            picks[book.category] = book
    return picks


def fit_budget(books: list[Book], budget: float) -> list[Book]:
    """The best rated books in stock that fit together in the budget.

    Greedy on purpose: goes down from 5 stars, cheapest first inside each rating, and takes
    a book whenever it still fits. Not the most stars per pound in theory, but it's what a
    person would do in the shop, and the list reads the same way.
    """
    left = budget
    picks = []
    for book in sorted((b for b in books if b.available), key=SORTS["stars"]):
        if book.price <= left + 1e-9:
            picks.append(book)
            left -= book.price
    return picks


def print_budget(picks: list[Book], budget: float) -> None:
    print(f"\n  With £{budget:.2f}:")
    if not picks:
        print("  no book in stock fits.")
        return
    for b in picks:
        print(f"  {'★' * b.rating:<5} £{b.price:>6.2f}  {shorten(b.title)}")
    spent = sum(b.price for b in picks)
    print(f"  {len(picks)} book(s), £{spent:.2f}, £{budget - spent:.2f} left.")


def load_watchlist(path: str) -> list[tuple[str, float | None]]:
    """Reads a watch list: one book per line, "title | top price" or just the title.

    The title can be a piece of it (case doesn't matter). Blank lines and lines starting
    with # are skipped. A price that isn't a number raises ValueError with the line number.
    """
    watch = []
    with open(path, encoding="utf-8-sig") as f:
        for number, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            title, _, price = line.partition("|")
            title, price = title.strip(), price.strip().lstrip("£").replace(",", ".")
            if not title:
                raise ValueError(f"line {number} has a price but no title")
            try:
                top = float(price) if price else None
            except ValueError:
                raise ValueError(f"line {number}: '{price}' isn't a price") from None
            watch.append((title, top))
    return watch


def load_read(path: str) -> set[str]:
    """Reads a list of books already read: one title per line, blank lines and # skipped."""
    with open(path, encoding="utf-8-sig") as f:
        lines = (" ".join(line.split()) for line in f)
        return {line.casefold() for line in lines if line and not line.startswith("#")}


def leave_out_read(books: list[Book], read: set[str]) -> list[Book]:
    """The books whose title isn't in the list. "Sapiens" also counts for "Sapiens: A Brief
    History of Humankind" and "Shakespeare's Sonnets" for the one with (Arden) after it, but a
    piece from the middle doesn't: having read "It" can't hide half the shop."""
    def names(title: str) -> set[str]:
        title = " ".join(title.split()).casefold()
        return {title, re.split(r"\s*[:(]", title)[0]}
    return [b for b in books if not names(b.title) & read]


def check_watchlist(watch: list[tuple[str, float | None]],
                    books: list[Book]) -> list[tuple[str, float | None, Book | None]]:
    """For each watched title, the cheapest book whose title has it (or None if none came up)."""
    result = []
    for text, top in watch:
        found = [b for b in books if text.lower() in b.title.lower()]
        result.append((text, top, min(found, key=lambda b: b.price) if found else None))
    return result


def print_watchlist(checked: list[tuple[str, float | None, Book | None]]) -> None:
    print("\n  Watch list:")
    for text, top, book in checked:
        if book is None:
            print(f"  ?  \"{text}\" didn't come up in the categories scraped this time")
            continue
        stock = "" if book.available else ", sold out"
        if top is None:
            print(f"  ·  £{book.price:.2f}  {shorten(book.title)}{stock}")
        elif book.price <= top + 1e-9:
            print(f"  ✓  £{book.price:.2f}  {shorten(book.title)} (at or below £{top:.2f}){stock}")
        else:
            print(f"  ·  £{book.price:.2f}  {shorten(book.title)} (£{book.price - top:.2f} above £{top:.2f}){stock}")
    hits = sum(1 for _, top, b in checked if b and top is not None and b.price <= top + 1e-9)
    if hits:
        print(f"  {hits} book(s) at the price you wanted.")


def export_html(books: list[Book], path: str) -> None:
    """A single page with every book as a card (cover, price, stars), grouped by category.

    The covers are linked straight from books.toscrape.com instead of downloaded, so the
    file stays small; it needs internet to show them.
    """
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    by_category = defaultdict(list)
    for book in books:
        by_category[book.category].append(book)

    sections = []
    for category, items in sorted(by_category.items()):
        cards = "".join(_card(b) for b in sorted(items, key=lambda b: (-b.rating, b.price)))
        sections.append(
            f'<section><h2>{escape(category)} <small>{len(items)} books · '
            f'avg £{mean(b.price for b in items):.2f}</small></h2>'
            f'<div class="grid">{cards}</div></section>'
        )

    summary = (f"{len(books)} books · {len(by_category)} categories · "
               f"£{min(b.price for b in books):.2f} to £{max(b.price for b in books):.2f}") if books else "No books scraped."
    with open(path, "w", encoding="utf-8") as f:
        f.write(HTML_PAGE.format(summary=escape(summary), sections="".join(sections)))


def _card(book: Book) -> str:
    stars = "★" * book.rating + "☆" * (5 - book.rating)
    cover = (f'<img src="{escape(book.cover)}" alt="" loading="lazy">' if book.cover
             else '<div class="no-cover">no cover</div>')
    stock = "in stock" if book.available else "out of stock"
    if book.available and book.copies is not None:
        stock = f"{book.copies} in stock"
    # shows up when the mouse stops on the card
    about = f' title="{escape(shorten(book.description, 300))}"' if book.description else ""
    return (
        f'<a class="card{"" if book.available else " out"}" href="{escape(book.url)}"'
        f' data-price="{book.price:.2f}" data-stars="{book.rating}"{about}>{cover}'
        f'<span class="title">{escape(book.title)}</span>'
        f'<span class="meta"><b>£{book.price:.2f}</b>'
        f'<span class="stars" aria-label="{book.rating} of 5 stars">{stars}</span></span>'
        f'<span class="stock">{stock}</span></a>'
    )


# kept here instead of a template file so the scraper is still a single pip install
HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Scraped books</title>
<style>
  :root {{ --bg: #f6f4ef; --card: #fff; --text: #222; --muted: #5f5b53; --accent: #8a5a00; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --bg: #1b1a18; --card: #26241f; --text: #eee; --muted: #b5afa3; --accent: #f0b85a; }}
  }}
  body {{ margin: 0; padding: 24px 16px; font-family: system-ui, sans-serif; background: var(--bg); color: var(--text); }}
  main {{ max-width: 1100px; margin: 0 auto; }}
  h1 {{ margin: 0 0 4px; }}
  .summary, small, .stock {{ color: var(--muted); }}
  small {{ font-size: .6em; font-weight: normal; margin-left: 8px; }}
  h2 {{ margin: 32px 0 12px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 14px; }}
  .card {{ display: flex; flex-direction: column; gap: 6px; padding: 10px; border-radius: 8px;
          background: var(--card); color: inherit; text-decoration: none; box-shadow: 0 1px 3px #0002; }}
  .card:hover, .card:focus-visible {{ outline: 2px solid var(--accent); }}
  .card.out {{ opacity: .6; }}
  img, .no-cover {{ width: 100%; aspect-ratio: 2 / 3; object-fit: cover; border-radius: 4px; background: #0001; }}
  .no-cover {{ display: grid; place-items: center; color: var(--muted); font-size: .8em; }}
  .title {{ font-size: .9em; line-height: 1.25; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
  .meta {{ display: flex; justify-content: space-between; align-items: baseline; }}
  .stars {{ color: var(--accent); letter-spacing: 1px; }}
  .stock {{ font-size: .75em; }}
  .filter {{ margin: 16px 0 0; display: flex; flex-wrap: wrap; align-items: center; gap: 10px 20px; }}
  .filter [type=search], .filter select {{ font: inherit; padding: 8px 10px; max-width: 100%; box-sizing: border-box;
                  border: 1px solid var(--muted); border-radius: 6px; background: var(--card); color: var(--text); }}
  [hidden] {{ display: none !important; }}
</style>
</head>
<body>
<main>
<h1>Scraped books</h1>
<p class="summary">{summary} · from <a href="https://books.toscrape.com">books.toscrape.com</a></p>
<p class="filter"><label>Filter by title <input type="search" id="filter" autocomplete="off"></label>
  <label>Order <select id="order" autocomplete="off">
    <option value="stars">best rated</option>
    <option value="price">cheapest</option>
    <option value="title">title</option>
  </select></label>
  <label><input type="checkbox" id="stock" autocomplete="off"> only in stock</label>
  <span id="shown" role="status"></span></p>
{sections}
</main>
<script>
  // hides the cards that don't match the title or the stock box, and the categories left empty
  const box = document.getElementById('filter');
  const shown = document.getElementById('shown');
  const stock = document.getElementById('stock');
  const order = document.getElementById('order');
  const title = card => card.querySelector('.title').textContent;
  const orders = {{
    stars: (a, b) => b.dataset.stars - a.dataset.stars || a.dataset.price - b.dataset.price,
    price: (a, b) => a.dataset.price - b.dataset.price || b.dataset.stars - a.dataset.stars,
    title: (a, b) => title(a).localeCompare(title(b)),
  }};
  function filter() {{
    const text = box.value.trim().toLowerCase();
    let count = 0;
    for (const section of document.querySelectorAll('section')) {{
      let left = 0;
      for (const card of section.querySelectorAll('.card')) {{
        card.hidden = !title(card).toLowerCase().includes(text) || (stock.checked && card.matches('.out'));
        if (!card.hidden) left++;
      }}
      section.hidden = left === 0;
      count += left;
    }}
    shown.textContent = text || stock.checked ? `${{count}} shown` : '';
  }}
  box.addEventListener('input', filter);
  stock.addEventListener('change', filter);
  // the order changes inside each category, the categories stay where they are
  order.addEventListener('change', () => {{
    for (const grid of document.querySelectorAll('.grid')) {{
      grid.append(...[...grid.children].sort(orders[order.value]));
    }}
  }});
</script>
</body>
</html>
"""

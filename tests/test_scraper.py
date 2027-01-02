"""
Scraper tests that don't hit the internet: they use sample HTML
with the same structure as books.toscrape.com.
"""

import csv
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import main  # noqa: E402
from src import scraper  # noqa: E402
from src.export import (almost_gone, best_by_category, check_watchlist, compare, export_csv, export_html, export_json, export_markdown, fit_budget, print_budget,  # noqa: E402
                        keep_matching, leave_out_read, load_previous, load_read, load_watchlist, print_almost_gone, print_changes, print_watchlist, print_report, remove_duplicates, shorten, sort_books)
from src.scraper import Book  # noqa: E402


def article(title, href, price, stars, stock="In stock"):
    return f"""
    <article class="product_pod">
      <div class="image_container"><a href="{href}"><img src="../../../../media/cache/{title[:3]}.jpg" alt="{title}"></a></div>
      <p class="star-rating {stars}"></p>
      <h3><a href="{href}" title="{title}">{title[:10]}...</a></h3>
      <div class="product_price">
        <p class="price_color">£{price}</p>
        <p class="instock availability">{stock}</p>
      </div>
    </article>"""


def page(articles, next_page=None):
    nav = f'<li class="next"><a href="{next_page}">next</a></li>' if next_page else ""
    return BeautifulSoup(f"<html><body>{''.join(articles)}<ul class='pager'>{nav}</ul></body></html>",
                         "html.parser")


CATEGORY_URL = "https://books.toscrape.com/catalogue/category/books/travel_2/index.html"


class TestExtraction(unittest.TestCase):
    def test_extracts_fields(self):
        soup = page([article("A Light in the Attic", "../../../a-light-in-the-attic_1000/index.html",
                             "51.77", "Three")])
        books = scraper.extract_books_from_page(soup, "Poetry", CATEGORY_URL)
        self.assertEqual(len(books), 1)
        book = books[0]
        self.assertEqual(book.title, "A Light in the Attic")
        self.assertEqual(book.price, 51.77)
        self.assertEqual(book.rating, 3)
        self.assertTrue(book.available)
        self.assertEqual(book.category, "Poetry")
        # urljoin resolves the "../" from the current page
        self.assertEqual(book.url, "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html")
        self.assertEqual(book.cover, "https://books.toscrape.com/media/cache/A L.jpg")

    def test_out_of_stock_and_unknown_rating(self):
        soup = page([article("X", "x/index.html", "10.00", "Zero", stock="Out of stock")])
        book = scraper.extract_books_from_page(soup, "C", CATEGORY_URL)[0]
        self.assertFalse(book.available)
        self.assertEqual(book.rating, 0)

    def test_skips_malformed_book(self):
        broken = '<article class="product_pod"><h3></h3></article>'
        soup = page([broken, article("Ok", "ok/index.html", "1.00", "One")])
        with redirect_stdout(StringIO()):
            books = scraper.extract_books_from_page(soup, "C", CATEGORY_URL)
        self.assertEqual([b.title for b in books], ["Ok"])

    def test_extracts_categories(self):
        soup = BeautifulSoup("""
            <ul class="nav nav-list"><li><a href="catalogue/category/books_1/index.html">Books</a>
              <ul>
                <li><a href="catalogue/category/books/travel_2/index.html"> Travel </a></li>
                <li><a href="catalogue/category/books/mystery_3/index.html"> Mystery </a></li>
              </ul></li></ul>""", "html.parser")
        categories = scraper.extract_categories(soup, max_categories=5)
        self.assertEqual(categories, [
            ("Travel", "https://books.toscrape.com/catalogue/category/books/travel_2/index.html"),
            ("Mystery", "https://books.toscrape.com/catalogue/category/books/mystery_3/index.html"),
        ])


    def test_picks_categories_by_name(self):
        soup = BeautifulSoup("""
            <ul class="nav nav-list"><li><a href="catalogue/category/books_1/index.html">Books</a>
              <ul>
                <li><a href="catalogue/category/books/travel_2/index.html"> Travel </a></li>
                <li><a href="catalogue/category/books/mystery_3/index.html"> Mystery </a></li>
                <li><a href="catalogue/category/books/poetry_23/index.html"> Poetry </a></li>
              </ul></li></ul>""", "html.parser")
        categories = scraper.extract_categories(soup, names=["poetry", "Does Not Exist", "MYSTERY"])
        self.assertEqual([name for name, _ in categories], ["Poetry", "Mystery"])


def book_page(stock="In stock (3 available)", description="<p>A  sad book. ...more</p>"):
    heading = f'<div id="product_description"><h2>Product Description</h2></div>{description}' if description else ""
    return BeautifulSoup(f"""
        <div class="product_main"><h1>A</h1><p class="instock availability"><i></i>
          {stock}
        </p></div>{heading}<table></table>
        <p class="instock availability">In stock (99 available)</p>""", "html.parser")


class TestDetails(unittest.TestCase):
    def test_copies_and_description(self):
        # the last "99 available" is from another book listed on the page
        self.assertEqual(scraper.extract_details(book_page()), (3, "A sad book.…"))
        self.assertEqual(scraper.extract_details(book_page("Out of stock", "")), (None, ""))
        self.assertEqual(scraper.extract_details(BeautifulSoup("<p>404</p>", "html.parser")), (None, ""))

    def test_a_page_that_fails_keeps_the_book(self):
        books = [Book(t, 1.0, 5, True, "C", t) for t in "ab"]
        with mock.patch.object(scraper, "get_page", side_effect=[None, book_page()]), \
                mock.patch.object(scraper.time, "sleep") as sleep:
            self.assertEqual(scraper.add_details(books, delay=2), 1)
        sleep.assert_called_once_with(2)
        self.assertEqual([b.copies for b in books], [None, 3])

    def test_files_only_get_the_columns_with_details(self):
        plain = Book("A", 1.0, 5, True, "C", "a")
        full = Book("B", 2.0, 4, True, "C", "b", copies=2, description='He said "hi" & left')
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "b.json")
            export_json([plain], path)
            self.assertNotIn("copies", load_previous(path)[0])
            export_json([plain, full], path)
            self.assertEqual([b["copies"] for b in load_previous(path)], [None, 2])
            path = os.path.join(folder, "b.csv")
            export_csv([plain, full], path)
            with open(path, encoding="utf-8-sig", newline="") as f:
                self.assertEqual([r["copies"] for r in csv.DictReader(f)], ["", "2"])
            path = os.path.join(folder, "b.html")
            export_html([plain, full], path)
            with open(path, encoding="utf-8") as f:
                html = f.read()
            self.assertIn("2 in stock", html)
            self.assertIn('title="He said &quot;hi&quot; &amp; left"', html)

    def test_almost_gone(self):
        def copies(title, n, stars=3):
            return Book(title, 1.0, stars, True, "C", title, copies=n)
        books = [copies("many", 20), copies("three", 3), copies("one", 1), copies("one, better", 1, 5),
                 copies("unknown", None)]
        self.assertEqual([b.title for b in almost_gone(books)], ["one, better", "one", "three"])
        with redirect_stdout(StringIO()) as out:
            print_almost_gone(books[-1:])
        self.assertEqual(out.getvalue(), "")
        with redirect_stdout(StringIO()) as out:
            print_almost_gone(books[:1])
        self.assertIn("none", out.getvalue())


class TestClosestName(unittest.TestCase):
    def test_suggests_the_category_meant(self):
        names = ["Travel", "Mystery", "Poetry", "Science Fiction"]
        self.assertEqual(scraper.closest_name("poetyr", names), "Poetry")
        self.assertEqual(scraper.closest_name("science fction", names), "Science Fiction")
        self.assertIsNone(scraper.closest_name("cooking", names))


class TestPagination(unittest.TestCase):
    def setUp(self):
        self.pages = {
            CATEGORY_URL: page([article("A", "a/index.html", "1.00", "One")], next_page="page-2.html"),
            CATEGORY_URL.replace("index.html", "page-2.html"):
                page([article("B", "b/index.html", "2.00", "Two")], next_page="page-3.html"),
            CATEGORY_URL.replace("index.html", "page-3.html"):
                page([article("C", "c/index.html", "3.00", "Five")]),
        }

    def scrape(self, max_pages):
        with mock.patch.object(scraper, "get_page", side_effect=self.pages.get), \
             mock.patch.object(scraper.time, "sleep") as sleep, \
             redirect_stdout(StringIO()):
            books = scraper.scrape_category(CATEGORY_URL, "Travel", max_pages=max_pages, delay=1)
        return books, sleep

    def test_follows_all_pages(self):
        books, sleep = self.scrape(max_pages=10)
        self.assertEqual([b.title for b in books], ["A", "B", "C"])
        self.assertEqual(sleep.call_count, 2)  # waits between pages, not after the last one

    def test_respects_page_limit(self):
        books, sleep = self.scrape(max_pages=2)
        self.assertEqual([b.title for b in books], ["A", "B"])
        self.assertEqual(sleep.call_count, 1)

    def test_stops_when_page_fails(self):
        with mock.patch.object(scraper, "get_page", return_value=None), redirect_stdout(StringIO()):
            self.assertEqual(scraper.scrape_category(CATEGORY_URL, "Travel"), [])


class TestExport(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.books = [
            Book("A", 10.0, 5, True, "Travel", "https://x/a"),
            Book("B", 20.0, 3, False, "Poetry", "https://x/b"),
            Book("A again", 10.0, 5, True, "Travel", "https://x/a"),
        ]

    def tearDown(self):
        self.folder.cleanup()

    def test_removes_duplicates_by_url(self):
        self.assertEqual([b.title for b in remove_duplicates(self.books)], ["A", "B"])

    def test_keep_matching(self):
        books = self.books[:2]
        self.assertEqual([b.title for b in keep_matching(books, max_price=15)], ["A"])
        self.assertEqual([b.title for b in keep_matching(books, min_stars=3)], ["A", "B"])
        self.assertEqual([b.title for b in keep_matching(books, min_stars=4)], ["A"])
        self.assertEqual([b.title for b in keep_matching(books, in_stock=True)], ["A"])
        self.assertEqual(keep_matching(books, max_price=5), [])
        self.assertEqual([b.title for b in keep_matching(books, min_price=15)], ["B"])
        self.assertEqual(keep_matching(books, min_price=15, max_price=15), [])

    def test_sort_books(self):
        books = [Book("b", 20.0, 3, True, "X", "https://x/1"), Book("A", 10.0, 3, True, "X", "https://x/2"),
                 Book("C", 30.0, 5, True, "X", "https://x/3")]
        self.assertEqual([b.title for b in sort_books(books, "price")], ["A", "b", "C"])
        self.assertEqual([b.title for b in sort_books(books, "stars")], ["C", "A", "b"])
        self.assertEqual([b.title for b in sort_books(books, "title")], ["A", "b", "C"])
        self.assertEqual([b.title for b in sort_books(books, None)], ["b", "A", "C"])

    def test_keep_matching_by_title(self):
        books = [Book("The Love Song", 10.0, 4, True, "Poetry", "https://x/1"),
                 Book("Travel Notes", 12.0, 2, True, "Travel", "https://x/2")]
        self.assertEqual([b.title for b in keep_matching(books, title="LOVE")], ["The Love Song"])
        self.assertEqual(len(keep_matching(books, title="  ")), 2)
        self.assertEqual(keep_matching(books, title="love", max_price=5), [])

    def test_csv(self):
        path = os.path.join(self.folder.name, "sub", "books.csv")
        export_csv(self.books[:2], path)
        with open(path, "rb") as f:
            self.assertTrue(f.read().startswith(b"\xef\xbb\xbf"))  # BOM for Excel
        with open(path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[1]["title"], "B")
        self.assertEqual(rows[1]["available"], "False")

    def test_json(self):
        path = os.path.join(self.folder.name, "books.json")
        export_json(self.books[:2], path)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)[0]["price"], 10.0)

    def test_markdown_table(self):
        path = os.path.join(self.folder.name, "sub", "books.md")
        books = self.books[:2] + [Book("Tea | Coffee [vol. 2]", 5.5, 0, True, "Food\nand Drink", "https://x/c")]
        export_markdown(books, path)
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0], "| # | Title | Price | Stars | In stock | Category |")
        self.assertEqual(lines[2], "| 1 | [A](https://x/a) | £10.00 | ★★★★★ | yes | Travel |")
        self.assertEqual(lines[3], "| 2 | [B](https://x/b) | £20.00 | ★★★ | no | Poetry |")
        # the | doesn't open a column, the brackets don't break the link, the line break stays out
        self.assertEqual(lines[4], "| 3 | [Tea \\| Coffee \\[vol. 2\\]](https://x/c) | £5.50 | ? | yes | Food and Drink |")
        self.assertEqual(len(lines), 5)
        export_markdown([], path)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "No books matched.\n")

    def test_compare_with_an_earlier_run(self):
        path = os.path.join(self.folder.name, "books.json")
        self.assertIsNone(load_previous(path))
        export_json([Book("A", 10.0, 5, True, "Travel", "https://x/a"),
                     Book("B", 20.0, 3, False, "Poetry", "https://x/b"),
                     Book("C", 5.0, 3, True, "Travel", "https://x/c"),
                     Book("D", 8.0, 3, True, "Mystery", "https://x/d")], path)
        now = [Book("A", 7.5, 5, True, "Travel", "https://x/a"),
               Book("B", 21.0, 3, False, "Poetry", "https://x/b"),
               Book("E", 9.0, 4, True, "Travel", "https://x/e")]
        changes = compare(load_previous(path), now)
        self.assertEqual([(b.title, old) for b, old in changes["cheaper"]], [("A", 10.0)])
        self.assertEqual([(b.title, old) for b, old in changes["pricier"]], [("B", 20.0)])
        self.assertEqual([b.title for b in changes["new"]], ["E"])
        # D is in a category that wasn't scraped this time, so it isn't "gone"
        self.assertEqual([b["title"] for b in changes["gone"]], ["C"])
        output = StringIO()
        with redirect_stdout(output):
            print_changes(changes)
        self.assertIn("↓ £10.00 → £7.50  A", output.getvalue())
        self.assertIn("1 gone: C", output.getvalue())
        with redirect_stdout(StringIO()) as quiet:
            print_changes(compare(load_previous(path)[:1], [Book("A", 10.0, 5, True, "Travel", "https://x/a")]))
        self.assertIn("nothing changed", quiet.getvalue())
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"not": "a list"}')
        with self.assertRaises(ValueError):
            load_previous(path)

    def test_budget_takes_the_best_rated_that_fit(self):
        books = [Book("Five dear", 40.0, 5, True, "Travel", "https://x/1"),
                 Book("Five cheap", 15.0, 5, True, "Travel", "https://x/2"),
                 Book("Five gone", 5.0, 5, False, "Travel", "https://x/3"),
                 Book("Four", 30.0, 4, True, "Poetry", "https://x/4"),
                 Book("Three", 9.5, 3, True, "Poetry", "https://x/5")]
        # 15 + 40 = 55, the 4 stars at 30 doesn't fit anymore, the 3 stars at 9.50 does
        self.assertEqual([b.title for b in fit_budget(books, 65)], ["Five cheap", "Five dear", "Three"])
        self.assertEqual(fit_budget(books, 5), [])
        with redirect_stdout(StringIO()) as out:
            print_budget(fit_budget(books, 65), 65)
            print_budget([], 5)
        self.assertIn("3 book(s), £64.50, £0.50 left.", out.getvalue())
        self.assertIn("no book in stock fits", out.getvalue())

    def test_watch_list(self):
        path = os.path.join(self.folder.name, "watch.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# books I want\n\nyeats | £20\nSapiens|50,00\nDune\njust looking\n")
        watch = load_watchlist(path)
        self.assertEqual(watch, [("yeats", 20.0), ("Sapiens", 50.0), ("Dune", None), ("just looking", None)])

        books = [Book("The Collected Poems of W.B. Yeats", 15.42, 5, True, "Poetry", "https://x/1"),
                 Book("Sapiens: A Brief History", 54.23, 5, False, "History", "https://x/2"),
                 Book("Dune", 30.0, 4, True, "Sci-Fi", "https://x/3"),
                 Book("Dune (old cover)", 12.0, 4, True, "Sci-Fi", "https://x/4")]
        checked = check_watchlist(watch, books)
        # the cheapest of the books that match
        self.assertEqual([b.url if b else None for _, _, b in checked],
                         ["https://x/1", "https://x/2", "https://x/4", None])
        with redirect_stdout(StringIO()) as out:
            print_watchlist(checked)
        text = out.getvalue()
        self.assertIn("✓  £15.42  The Collected Poems of W.B. Yeats (at or below £20.00)", text)
        self.assertIn("£4.23 above £50.00), sold out", text)
        self.assertIn("·  £12.00  Dune (old cover)\n", text)
        self.assertIn('"just looking" didn\'t come up', text)
        self.assertIn("1 book(s) at the price you wanted.", text)

    def test_watch_list_with_a_bad_price(self):
        path = os.path.join(self.folder.name, "watch.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("Dune | 20\nSapiens | cheap\n")
        with self.assertRaisesRegex(ValueError, "line 2: 'cheap'"):
            load_watchlist(path)

    def test_books_already_read_are_left_out(self):
        path = os.path.join(self.folder.name, "read.txt")
        with open(path, "w", encoding="utf-8-sig") as f:
            f.write("# 2026\n\nsapiens\nIT\n  The  Black Maria \nShakespeare's Sonnets\n")
        titles = ["Sapiens: A Brief History of Humankind", "It", "It's Only the Himalayas", "The Black Maria",
                  "Shakespeare's Sonnets (Arden)", "Sapiens and Friends", "A Light in the Attic"]
        books = [Book(t, 20.0, 5, True, "Any", f"https://x/{i}") for i, t in enumerate(titles)]
        kept = leave_out_read(books, load_read(path))
        self.assertEqual([b.title for b in kept], ["It's Only the Himalayas", "Sapiens and Friends", "A Light in the Attic"])
        self.assertEqual(leave_out_read(books, set()), books)

    def test_best_pick_in_each_category(self):
        books = [Book("Poem dear", 30.0, 5, True, "Poetry", "https://x/1"),
                 Book("Poem cheap", 12.0, 5, True, "Poetry", "https://x/2"),
                 Book("Poem gone", 5.0, 5, False, "Poetry", "https://x/3"),
                 Book("Trip", 8.0, 2, True, "Travel", "https://x/4"),
                 Book("Trip four", 40.0, 4, True, "Travel", "https://x/5"),
                 Book("Sold out", 9.0, 5, False, "Mystery", "https://x/6")]
        picks = best_by_category(books)
        # stars come before price, and a category with nothing in stock has no pick
        self.assertEqual({c: b.title for c, b in picks.items()}, {"Poetry": "Poem cheap", "Travel": "Trip four"})
        with redirect_stdout(StringIO()) as out:
            print_report(books)
        self.assertIn("Best pick in each category", out.getvalue())
        self.assertIn("Poetry                ★★★★★ £ 12.00  Poem cheap", out.getvalue())
        # a single category is already the whole report, no need for the section
        with redirect_stdout(StringIO()) as out:
            print_report(books[:2])
        self.assertNotIn("Best pick", out.getvalue())

    def test_report(self):
        output = StringIO()
        with redirect_stdout(output):
            print_report(self.books[:2])
            print_report([])
        text = output.getvalue()
        self.assertIn("Total books:     2", text)
        self.assertIn("Average price:   £15.00", text)
        self.assertIn("In stock:        1 of 2", text)
        self.assertIn("Cheapest:        £10.00  A\n", text)
        self.assertIn("Most expensive:  £20.00  B\n", text)
        self.assertIn("★★★★★    1 " + "█" * 20, text)
        self.assertIn("   ★★    0\n", text)
        self.assertIn("No books scraped", text)

    def test_html_gallery(self):
        path = os.path.join(self.folder.name, "gallery.html")
        books = self.books[:2] + [Book("<b>Tags</b> & co", 5.5, 0, True, "Travel", "https://x/c")]
        export_html(books, path)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("3 books · 2 categories · £5.50 to £20.00", text)
        self.assertIn("&lt;b&gt;Tags&lt;/b&gt; &amp; co", text)  # titles are escaped
        self.assertIn('aria-label="5 of 5 stars">★★★★★', text)
        self.assertIn('class="card out"', text)  # B is out of stock
        self.assertIn("no cover", text)
        # 5-star books first inside a category
        self.assertLess(text.index(">A<"), text.index("Tags"))
        # a box to filter the cards by title, working without a server
        self.assertIn('<input type="search" id="filter"', text)
        self.assertIn("card.hidden = !title(card)", text)
        # the order and stock boxes read these from the cards
        self.assertIn('<select id="order"', text)
        self.assertIn('<input type="checkbox" id="stock"', text)
        self.assertIn('data-price="5.50" data-stars="0"', text)

    def test_html_without_books(self):
        path = os.path.join(self.folder.name, "empty.html")
        export_html([], path)
        with open(path, encoding="utf-8") as f:
            self.assertIn("No books scraped.", f.read())

    def test_shorten(self):
        self.assertEqual(shorten("Booked"), "Booked")
        long_title = "The Collected Poems of W.B. Yeats (The Collected Works)"
        self.assertLessEqual(len(shorten(long_title)), 40)
        self.assertTrue(shorten(long_title).endswith("…"))


class TestArgs(unittest.TestCase):
    def refused(self, *argv):
        with redirect_stdout(StringIO()), mock.patch("sys.stderr", StringIO()) as err, \
                self.assertRaises(SystemExit):
            main.read_args(list(argv))
        return err.getvalue()

    def test_negative_numbers_are_refused_before_scraping(self):
        self.assertIn("--delay can't be negative", self.refused("--delay", "-1"))
        self.assertIn("--max-price can't be negative", self.refused("--max-price", "-5"))
        self.assertIn("greater than zero", self.refused("--pages", "0"))
        self.assertIn("above --max-price", self.refused("--min-price", "30", "--max-price", "10"))

    def test_limit(self):
        self.assertIn("--limit must be greater than zero", self.refused("--limit", "0"))
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(main.read_args(["--limit", "5"]).limit, 5)
        self.assertIn("without --sort", out.getvalue())
        with redirect_stdout(StringIO()) as out:
            main.read_args(["--limit", "5", "--sort", "price"])
        self.assertEqual(out.getvalue(), "")

    def test_budget_must_be_positive(self):
        self.assertIn("--budget must be greater than zero", self.refused("--budget", "0"))
        self.assertEqual(main.read_args(["--budget", "50"]).budget, 50)

    def test_list_categories_prints_them_and_stops(self):
        site = [("Travel", "u1"), ("Mystery", "u2"), ("Historical Fiction", "u3"), ("Poetry", "u4")]
        with mock.patch.object(main, "get_categories", return_value=site) as get, \
                mock.patch.object(main, "scrape_category") as scrape, redirect_stdout(StringIO()) as out:
            self.assertEqual(main.main(["--list-categories"]), 0)
        get.assert_called_once()
        scrape.assert_not_called()
        self.assertIn("4 categories", out.getvalue())
        self.assertIn("Historical Fiction", out.getvalue())
        with mock.patch.object(main, "get_categories", return_value=[]), redirect_stdout(StringIO()) as out:
            self.assertEqual(main.main(["--list-categories"]), 1)

    def test_columns_fill_top_to_bottom(self):
        names = ["Art", "Crime", "Fantasy", "Horror", "Poetry"]
        # 9 wide each, two fit in 20: three rows, read down the first column first
        self.assertEqual(main.columns(names, width=20), "Art      Horror\nCrime    Poetry\nFantasy")
        self.assertEqual(main.columns(["Travel"], width=5), "Travel")
        self.assertEqual(main.columns([]), "")

    def test_zero_delay_is_fine(self):
        self.assertEqual(main.read_args(["--delay", "0"]).delay, 0)


if __name__ == "__main__":
    unittest.main()

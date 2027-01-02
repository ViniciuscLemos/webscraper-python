"""Scrapes books from books.toscrape.com and saves them to Postgres or to CSV/JSON."""

import argparse
import sys

from src.scraper import add_details, closest_name, get_categories, scrape_category


def read_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scrapes books from books.toscrape.com.")
    parser.add_argument("--categories", type=int, default=4,
                        help="how many categories to scrape (default: 4)")
    parser.add_argument("--category", action="append", metavar="NAME",
                        help="scrapes only this category (can repeat, e.g. --category Mystery --category Poetry)")
    parser.add_argument("--pages", type=int, default=3,
                        help="max pages per category (default: 3)")
    parser.add_argument("--delay", type=float, default=0.8,
                        help="seconds to wait between pages (default: 0.8)")
    parser.add_argument("--min-price", type=float, metavar="POUNDS",
                        help="only keeps books from this price up")
    parser.add_argument("--max-price", type=float, metavar="POUNDS",
                        help="only keeps books up to this price")
    parser.add_argument("--min-stars", type=int, choices=range(1, 6), metavar="1-5",
                        help="only keeps books with at least this many stars")
    parser.add_argument("--in-stock", action="store_true",
                        help="only keeps books that are in stock")
    parser.add_argument("--title", metavar="TEXT",
                        help="only keeps books with this text in the title")
    parser.add_argument("--sort", choices=("price", "stars", "title"),
                        help="order of the books in the CSV/JSON: cheapest, best rated or by title")
    parser.add_argument("--limit", type=int, metavar="N",
                        help="keeps only the first N books, after the filters and --sort "
                             "(with --sort price, the N cheapest)")
    parser.add_argument("--budget", type=float, metavar="POUNDS",
                        help="at the end, the best rated books in stock that fit together in this much money")
    parser.add_argument("--watch", metavar="FILE",
                        help="a text file with books you want, one per line as \"title | top price\": "
                             "at the end, says which ones are at that price or below")
    parser.add_argument("--read", metavar="FILE",
                        help="a text file with the books you've already read, one title per line: "
                             "they're left out of everything else")
    parser.add_argument("--details", action="store_true",
                        help="opens the page of each book kept to get how many copies are left and the "
                             "description (one more request per book)")
    parser.add_argument("--list-categories", action="store_true",
                        help="prints every category on the site, to use with --category, and stops")
    parser.add_argument("--no-db", action="store_true",
                        help="doesn't use PostgreSQL; only exports the files")
    parser.add_argument("--csv", metavar="FILE",
                        help="exports the books to a CSV file")
    parser.add_argument("--json", metavar="FILE",
                        help="exports the books to a JSON file")
    parser.add_argument("--md", metavar="FILE",
                        help="exports the books to a Markdown table, to paste in an issue or a note")
    parser.add_argument("--compare", metavar="FILE",
                        help="a JSON from an earlier run (--json): says which prices went down or up "
                             "and which books are new or gone. It can be the same file --json writes")
    parser.add_argument("--html", metavar="FILE",
                        help="saves a gallery page with covers, prices and stars")
    args = parser.parse_args(argv)

    if args.no_db and not (args.csv or args.json or args.html or args.md):
        args.csv = "output/books.csv"
    if args.categories < 1 or args.pages < 1:
        parser.error("--categories and --pages must be greater than zero")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be greater than zero")
    if args.limit and not args.sort:
        # without an order, "the first N" would just be whatever was scraped first
        print("Note: --limit without --sort keeps the first books in the order they were scraped.")
    # a negative delay used to get all the way to time.sleep and crash after the first page
    if args.delay < 0:
        parser.error("--delay can't be negative")
    if args.budget is not None and args.budget <= 0:
        parser.error("--budget must be greater than zero")
    if args.max_price is not None and args.max_price < 0:
        parser.error("--max-price can't be negative")
    if args.min_price is not None and args.max_price is not None and args.min_price > args.max_price:
        parser.error("--min-price is above --max-price, no book would be left")
    return args


def columns(names: list[str], width: int = 78) -> str:
    """The names in as many columns as fit in `width`, filled top to bottom like `ls`."""
    if not names:
        return ""
    cell = max(len(n) for n in names) + 2
    per_row = max(1, width // cell)
    rows = -(-len(names) // per_row)
    lines = []
    for r in range(rows):
        row = [names[c * rows + r] for c in range(per_row) if c * rows + r < len(names)]
        lines.append("".join(name.ljust(cell) for name in row).rstrip())
    return "\n".join(lines)


def list_categories() -> int:
    # one request and nothing else: no database, no scraping
    names = [name for name, _ in get_categories(max_categories=1000)]
    if not names:
        print("Couldn't get the categories. Check your internet connection.")
        return 1
    print(f"{len(names)} categories on books.toscrape.com:\n")
    print(columns(names))
    print('\nUse them with --category, e.g. --category "Science Fiction" (case doesn\'t matter).')
    return 0


def main(argv=None) -> int:
    # On Windows, with the output redirected to a file (python main.py > log.txt),
    # Python uses cp1252 and breaks on the ★ and £ in the report
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    args = read_args(argv)
    if args.list_categories:
        return list_categories()

    print("=" * 50)
    print("  BOOK WEB SCRAPER")
    print("  Source: books.toscrape.com")
    print("=" * 50)

    conn = None
    if args.no_db:
        print("\n[1/4] No database mode: the data will only be saved to files.")
    else:
        print("\n[1/4] Connecting to the database...")
        try:
            # imported here so whoever uses --no-db doesn't need psycopg2
            from src.database import connect, create_tables
            conn = connect()
            create_tables(conn)
            print("      Connected!")
        except Exception as e:
            print(f"      Connection error: {e}")
            print("\n      Tip: check the settings in the .env file")
            print("      Make sure PostgreSQL is running,")
            print("      or run without a database: python main.py --no-db")
            return 1

    try:
        print("\n[2/4] Getting the categories from the site...")
        categories = get_categories(max_categories=args.categories, names=args.category)

        if args.category:
            found = {name.lower() for name, _ in categories}
            missing = [n for n in args.category if n.strip().lower() not in found]
            if missing:
                # one more request, only when something was typed wrong, to suggest the right name
                available = [name for name, _ in get_categories(max_categories=1000)]
                for name in missing:
                    guess = closest_name(name, available)
                    hint = f" (did you mean {guess}?)" if guess else ""
                    print(f"      Not found on the site: {name}{hint}")

        if not categories:
            print("      Error: no categories to scrape.")
            print("      Check your internet connection or the category names.")
            return 1

        print(f"      {len(categories)} category(ies):")
        for name, _ in categories:
            print(f"        - {name}")

        print("\n[3/4] Scraping books...")
        all_books = []
        for name, url in categories:
            all_books.extend(scrape_category(
                category_url=url,
                category_name=name,
                max_pages=args.pages,
                delay=args.delay,
            ))

        print(f"\n  Total scraped: {len(all_books)} books")

        print("\n[4/4] Saving the data...")
        from src.export import (compare, export_csv, export_html, export_json, export_markdown, fit_budget,
                                check_watchlist, keep_matching, leave_out_read, load_previous,
                                load_read, load_watchlist,
                                print_almost_gone, print_budget,
                                print_changes, print_report, print_watchlist, remove_duplicates, sort_books)
        watch = None
        if args.watch:
            try:
                watch = load_watchlist(args.watch)
            except (ValueError, OSError) as error:
                print(f"      Couldn't read the watch list {args.watch}: {error}")
        read = set()
        if args.read:
            try:
                read = load_read(args.read)
            except (ValueError, OSError) as error:
                print(f"      Couldn't read the list of read books {args.read}: {error}")
        previous = None
        if args.compare:
            # read before the exports, since --json may be about to write over this same file
            try:
                previous = load_previous(args.compare)
            except (ValueError, OSError) as error:
                print(f"      Couldn't read {args.compare} to compare: {error}")
            else:
                if previous is None:
                    print(f"      {args.compare} doesn't exist yet, nothing to compare this time.")
        all_books = remove_duplicates(all_books)
        # checked before the filters, a book you're watching shouldn't vanish because of --max-price
        watched = check_watchlist(watch, all_books) if watch else None
        if read:
            before = len(all_books)
            all_books = leave_out_read(all_books, read)
            print(f"      {before - len(all_books)} book(s) you've already read left out.")
        if (args.max_price is not None or args.min_price is not None or args.min_stars
                or args.in_stock or args.title):
            before = len(all_books)
            all_books = keep_matching(all_books, args.max_price, args.min_stars, args.in_stock, args.title,
                                      min_price=args.min_price)
            print(f"      {before - len(all_books)} book(s) left out by the filters, {len(all_books)} kept.")
        all_books = sort_books(all_books, args.sort)
        if args.limit and len(all_books) > args.limit:
            print(f"      Keeping the first {args.limit} of {len(all_books)} ({args.sort or 'scraped'} order).")
            all_books = all_books[:args.limit]
        if args.details and all_books:
            # after the filters, so it doesn't open pages of books that were left out
            print(f"      Opening the page of {len(all_books)} book(s) for the details...")
            done = add_details(all_books, args.delay)
            if done < len(all_books):
                print(f"      {len(all_books) - done} page(s) didn't open, those books stay without details.")

        if args.csv:
            export_csv(all_books, args.csv)
            print(f"      CSV saved to: {args.csv}")
        if args.json:
            export_json(all_books, args.json)
            print(f"      JSON saved to: {args.json}")
        if args.html:
            export_html(all_books, args.html)
            print(f"      Gallery saved to: {args.html}")
        if args.md:
            export_markdown(all_books, args.md)
            print(f"      Markdown table saved to: {args.md}")

        if previous is not None:
            print_changes(compare(previous, all_books))

        if conn is not None:
            from src.database import insert_books, generate_report
            total_saved = insert_books(conn, all_books)
            print(f"      {total_saved} books saved/updated in the database!")
            generate_report(conn)
        else:
            print_report(all_books)
        if args.details:
            print_almost_gone(all_books)
        if args.budget:
            print_budget(fit_budget(all_books, args.budget), args.budget)
        if watched:
            print_watchlist(watched)
    finally:
        if conn is not None:
            conn.close()

    print("\nScraping finished!")
    return 0


if __name__ == "__main__":
    sys.exit(main())

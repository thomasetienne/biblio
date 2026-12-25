import argparse
import asyncio
import json
import re
import sys
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

from .catalogue import canonical_isbn, digest
from .client import ERRORS, Biblio
from .downloads import DOWNLOADS, dump
from .sources import Unavailable

SORTS = (
    "relevance",
    "newest",
    "oldest",
    "largest",
    "smallest",
    "newest_added",
    "oldest_added",
)


def isbn_value(value):
    normalized = canonical_isbn(value)
    if normalized is None:
        raise argparse.ArgumentTypeError("Indique un ISBN-10 ou ISBN-13 valide.")
    return normalized


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("entier strictement positif requis")
    return number


def parser():
    cli = argparse.ArgumentParser(prog="biblio")
    cli.add_argument(
        "--version", action="version", version=f"biblio {version('biblio-cli')}"
    )
    cli.add_argument("--config", type=Path)
    commands = cli.add_subparsers(dest="command", required=True)
    find = commands.add_parser("search")
    find.add_argument("query", nargs="?")
    find.add_argument("--lang")
    find.add_argument("--ext")
    find.add_argument("--sort", choices=SORTS, default="relevance")
    find.add_argument("--limit", type=positive, default=25, help="limite par source")
    find.add_argument("--isbn", type=isbn_value)
    find.add_argument("--offline", action="store_true")
    find.add_argument("--refresh", action="store_true")
    output = find.add_mutually_exclusive_group()
    output.add_argument("--download", action="store_true")
    output.add_argument("--json", action="store_true")
    get = commands.add_parser("download", aliases=["get"])
    get.add_argument("md5", nargs="*", type=digest)
    get.add_argument("--file", type=Path)
    get.add_argument("--resume", action="store_true")
    get.add_argument("--isbn", type=isbn_value)
    get.add_argument("--ext")
    for command in (get, find):
        command.add_argument("-o", "--output-dir", type=Path, default=DOWNLOADS)
    commands.add_parser("links").add_argument("md5", type=digest)
    commands.add_parser("sources")
    torrent = commands.add_parser("torrent")
    choice = torrent.add_mutually_exclusive_group(required=True)
    choice.add_argument("md5", nargs="?", type=digest)
    choice.add_argument("--collection")
    torrent.add_argument("--limit", type=positive)
    load = commands.add_parser("import")
    choice = load.add_mutually_exclusive_group(required=True)
    choice.add_argument("path", nargs="?", type=Path)
    choice.add_argument("--dump", type=Path, metavar="DOSSIER")
    return cli


def size_bytes(book):
    match = re.match(r"([\d.,]+)\s*([KMG]?)", book.size, re.IGNORECASE)
    if not match:
        return 0
    units = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3}
    return float(match[1].replace(",", ".")) * units[match[2].upper()]


async def search(client, args):
    query = args.isbn or args.query or input("Titre, auteur ou ISBN > ")
    books = await client.search(
        query, args.limit, offline=args.offline, refresh=args.refresh
    )
    for source, error in client.errors.items():
        print(f"{source} indisponible — {error}", file=sys.stderr)
    if args.lang:
        aliases = {"fr": "french", "en": "english", "de": "german", "es": "spanish"}
        lang = args.lang.lower()
        books = [b for b in books if b.language.lower() in (lang, aliases.get(lang))]
    if args.ext:
        books = [b for b in books if b.format == args.ext.lower()]
    if args.sort != "relevance":
        key = {
            "newest": "year",
            "oldest": "year",
            "newest_added": "added",
            "oldest_added": "added",
        }.get(args.sort)
        books.sort(
            key=(lambda b: getattr(b, key)) if key else size_bytes,
            reverse=args.sort in ("newest", "newest_added", "largest"),
        )
    if args.json:
        print(json.dumps([asdict(book) for book in books], ensure_ascii=False))
    if not books:
        print("Aucun résultat dans les sources consultées.", file=sys.stderr)
        return 1
    if not args.json:
        for i, book in enumerate(books, 1):
            print(f"{i:>3}. {book.title} — {', '.join(book.authors)}")
            print(
                f"     {book.md5}  {book.source}  {book.year} {book.language} {book.format} {book.size}"
            )
    if args.download:
        choice = input("Numéro du livre à télécharger (Entrée pour quitter) > ").strip()
        if choice:
            if not choice.isdigit() or not 1 <= int(choice) <= len(books):
                raise ValueError("numéro hors liste")
            print(await client.download(books[int(choice) - 1].md5, args.output_dir))
    return 0


async def run(args):
    async with Biblio(config=args.config) as client:
        if args.command == "search":
            return await search(client, args)
        if args.command in ("download", "get"):
            ids = args.md5
            if args.file:
                ids.extend(args.file.read_text().split())
            if not ids and not args.resume:
                raise ValueError("indiquer un MD5, --file ou --resume")
            if args.isbn:
                await client.search(args.isbn)
            if args.ext:
                for md5 in ids:
                    book = client.storage.lookup(digest(md5))
                    if args.ext and book.format and book.format != args.ext.lower():
                        raise ValueError("format différent de celui de la fiche")
            results = await client.batch(ids, args.output_dir, resume=args.resume)
            for md5, path in results.items():
                print(md5, path or "échec")
            return int(any(path is None for path in results.values()))
        if args.command == "links":
            print(*await client.links(args.md5), sep="\n")
        elif args.command == "sources":
            for item in await client.sources():
                print(item["source"], item["mirror"], item["status"])
        elif args.command == "import":
            if args.dump:
                print(await dump(client.client, client.config["dump_url"], args.dump))
            else:
                print(client.import_books(args.path), "fiches importées")
        elif args.collection:
            result = await client.index_torrents(args.collection, args.limit)
            print(json.dumps(result, ensure_ascii=False))
            return int(bool(result["errors"]))
        else:
            matches = client.torrent(args.md5)
            if not matches:
                raise Unavailable("MD5 absent de l’index torrent local")
            print(json.dumps(matches, ensure_ascii=False))
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return asyncio.run(run(args))
    except (*ERRORS, EOFError) as exc:
        print(exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def entrypoint():
    raise SystemExit(main())

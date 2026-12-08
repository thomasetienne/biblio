"""Chercher dans Anna’s Archive et récupérer l’édition choisie sans compte."""

import argparse
from importlib.metadata import version
import json
from pathlib import Path
import re
import sys

import httpx
from anna.errors import AnnaError

from .catalogue import MD5, book_details, canonical_isbn, catalogue_client, find_books
from .downloads import DOWNLOADS, DownloadResult, anonymous_environment, download

SORTS = ("relevance", "newest", "oldest", "largest", "smallest", "newest_added", "oldest_added")


def md5_value(value):
    if not MD5.fullmatch(value):
        raise argparse.ArgumentTypeError("Le MD5 doit contenir 32 caractères hexadécimaux.")
    return value.lower()


def isbn_value(value):
    normalized = canonical_isbn(value)
    if normalized is None:
        raise argparse.ArgumentTypeError("Indique un ISBN-10 ou ISBN-13 valide.")
    return normalized


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="biblio", description=__doc__)
    parser.add_argument("--version", action="version", version=f"biblio {version('biblio-cli')}")
    subcommands = parser.add_subparsers(dest="command", required=True)

    find = subcommands.add_parser("search", help="Chercher dans le catalogue Anna’s Archive")
    find.add_argument("query", nargs="?", metavar="TITRE", help="Invite si le titre est omis")
    find.add_argument("--lang", help="Langue du résultat, par exemple fr ou en")
    find.add_argument("--ext", help="Format du fichier, par exemple epub ou pdf")
    find.add_argument("--sort", choices=SORTS, default="relevance", help="Tri Anna’s Archive")
    find.add_argument("--limit", type=int, default=10, help="Nombre de résultats (10 par défaut)")
    output = find.add_mutually_exclusive_group()
    output.add_argument("--download", action="store_true", help="Choisir un résultat à télécharger")
    output.add_argument("--json", action="store_true", help="Écrire les résultats en JSON, sans invite")
    find.add_argument("--isbn", type=isbn_value, help="ISBN de l’édition pour le repli")
    find.add_argument("-o", "--output-dir", type=Path, default=DOWNLOADS)

    get = subcommands.add_parser("get", help="Télécharger la copie choisie et essayer les sources sans compte")
    get.add_argument("md5", type=md5_value, metavar="MD5")
    get.add_argument("--isbn", type=isbn_value, help="ISBN de l’édition pour le repli")
    get.add_argument("--ext", help="Format à respecter lors du repli")
    get.add_argument("-o", "--output-dir", type=Path, default=DOWNLOADS)

    args = parser.parse_args(argv)
    if args.command == "search":
        if args.limit < 1:
            parser.error("--limit doit être supérieur à zéro.")
        if args.json and not (args.query and args.query.strip()):
            parser.error("--json nécessite un titre, un auteur ou un ISBN en argument.")

    env = anonymous_environment()
    with catalogue_client() as client:
        if args.command == "get":
            return report_download(download(client, args.md5, args.output_dir, env, isbn=args.isbn, ext=args.ext))
        if args.query is None:
            args.query = input("Quel livre cherches-tu ? ").strip()
            if not args.query:
                return 0
            args.download = True
        return search(client, args, env)


def search(client, args, env):
    records = find_books(
        client, args.query, lang=args.lang, ext=args.ext,
        sort="" if args.sort == "relevance" else args.sort, limit=args.limit,
    )
    if args.json:
        print(json.dumps([book_details(record) for record in records]))
        return 0

    if not records:
        print("Aucun résultat avec un MD5 dans Anna’s Archive.", file=sys.stderr)
        return 1

    for number, record in enumerate(records, start=1):
        details = " · ".join(filter(None, (record.author, record.language, record.format, record.size)))
        print(f"{number:>2}. {record.title}\n    {details}\n    {record.md5}")

    if args.download:
        choice = input("Numéro du livre à télécharger (Entrée pour quitter) : ").strip()
        if choice:
            if not re.fullmatch(r"[0-9]{1,6}", choice) or not 1 <= int(choice) <= len(records):
                raise RuntimeError("Choisis un numéro affiché dans la liste.")
            record = records[int(choice) - 1]
            return report_download(download(
                client, record.md5.lower(), args.output_dir, env,
                isbn=args.isbn or canonical_isbn(args.query), ext=args.ext, selected_format=record.format,
            ))
    return 0


def report_download(result: DownloadResult) -> int:
    if result.path is not None:
        print(result.path)
    return result.status


def entrypoint():
    try:
        return main()
    except (RuntimeError, OSError, AnnaError, httpx.HTTPError) as error:
        print(f"biblio — {error}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(entrypoint())

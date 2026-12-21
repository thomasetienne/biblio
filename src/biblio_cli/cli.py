"""Search independent bibliographic sources and retrieve verified open ebooks."""

import argparse
from importlib.metadata import version
import json
from pathlib import Path
import re
import sys

import httpx

from .catalogue import MD5, canonical_isbn
from .downloads import DOWNLOADS, DownloadResult
from .open_files import download_open, import_file
from .sources import PROVIDERS, search_books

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


def identifier_value(value):
    if MD5.fullmatch(value) or re.fullmatch(
        r"(?:gutenberg:[0-9]+|doab:[0-9a-f]{24}|openlibrary:OL[0-9]+[MW])", value
    ):
        return value
    raise argparse.ArgumentTypeError(
        "Choisis un source_id retourné par search ou un MD5 historique avec ISBN."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="biblio", description=__doc__)
    parser.add_argument(
        "--version", action="version", version=f"biblio {version('biblio-cli')}"
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    find = subcommands.add_parser(
        "search", help="Chercher dans les catalogues bibliographiques"
    )
    find.add_argument(
        "query", nargs="?", metavar="TITRE", help="Invite si le titre est omis"
    )
    find.add_argument("--lang", help="Langue, par exemple fr ou en")
    find.add_argument("--ext", help="Format, par exemple epub ou pdf")
    find.add_argument("--sort", choices=SORTS, default="relevance")
    find.add_argument("--limit", type=int, default=10)
    find.add_argument("--source", choices=("all", *PROVIDERS), default="all")
    output = find.add_mutually_exclusive_group()
    output.add_argument(
        "--download", action="store_true", help="Choisir un fichier ouvert"
    )
    output.add_argument("--json", action="store_true", help="Écrire un tableau JSON")
    output.add_argument(
        "--details",
        action="store_true",
        help="Écrire livres et états des fournisseurs en JSON",
    )
    find.add_argument("--isbn", type=isbn_value, help="ISBN exact pour la récupération")
    find.add_argument("-o", "--output-dir", type=Path, default=DOWNLOADS)
    get = subcommands.add_parser(
        "get", help="Récupérer le fichier ouvert de la source choisie"
    )
    get.add_argument("identifier", type=identifier_value, metavar="SOURCE_ID")
    get.add_argument("--isbn", type=isbn_value)
    get.add_argument("--ext")
    get.add_argument("-o", "--output-dir", type=Path, default=DOWNLOADS)
    local = subcommands.add_parser(
        "import", help="Vérifier et importer un EPUB/PDF local acquis par l’utilisateur"
    )
    local.add_argument("file", type=Path)
    local.add_argument("--ext")
    local.add_argument("-o", "--output-dir", type=Path, default=DOWNLOADS)
    args = parser.parse_args(argv)
    if args.command == "import":
        return report_download(import_file(args.file, args.output_dir, args.ext))
    if args.command == "get":
        return report_download(
            download_open(
                args.identifier, args.output_dir, isbn=args.isbn, ext=args.ext
            )
        )
    if args.limit < 1:
        parser.error("--limit doit être supérieur à zéro.")
    if args.sort in ("largest", "smallest"):
        parser.error(
            "Les catalogues ne fournissent pas de tailles de fichier fiables pour ce tri."
        )
    if (args.json or args.details) and not (args.query and args.query.strip()):
        parser.error("La sortie JSON nécessite un titre, un auteur ou un ISBN.")
    if args.query is None:
        args.query = input("Quel livre cherches-tu ? ").strip()
        if not args.query:
            return 0
        args.download = True
    return search(args)


def search(args):
    result = search_books(
        args.query.strip(),
        lang=args.lang,
        ext=args.ext,
        sort=args.sort,
        limit=args.limit,
        provider=args.source,
    )
    records = result["books"]
    failed = [
        source
        for source in result["sources"]
        if source["status"] not in ("ok", "not_applicable")
    ]
    for source in failed:
        print(
            f"{source['source']} · {source['status']} · {source.get('detail', '')}",
            file=sys.stderr,
        )
    if args.json or args.details:
        print(json.dumps(result if args.details else records, ensure_ascii=False))
        return 1 if not records and failed else 0
    if not records:
        print(
            "Aucun résultat disponible dans les catalogues consultés.", file=sys.stderr
        )
        return 1
    for number, record in enumerate(records, 1):
        details = " · ".join(
            filter(
                None,
                (
                    record["author"],
                    record["language"],
                    record["format"],
                    record["access"],
                ),
            )
        )
        print(
            f"{number:>2}. {record['title']}\n    {details}\n    {record['source_id']} · {record['url']}"
        )
    if args.download:
        choice = input("Numéro du livre à télécharger (Entrée pour quitter) : ").strip()
        if choice:
            if not re.fullmatch(r"[0-9]{1,6}", choice) or not 1 <= int(choice) <= len(
                records
            ):
                raise RuntimeError("Choisis un numéro affiché dans la liste.")
            record = records[int(choice) - 1]
            return report_download(
                download_open(
                    record["source_id"],
                    args.output_dir,
                    isbn=args.isbn or canonical_isbn(args.query),
                    ext=args.ext or record["format"] or None,
                )
            )
    return 0


def report_download(result: DownloadResult) -> int:
    if result.path is not None:
        if result.sha256:
            print(f"SHA-256 {result.sha256} · {result.format}", file=sys.stderr)
        print(result.path)
    return result.status


def entrypoint():
    try:
        return main()
    except (RuntimeError, OSError, httpx.HTTPError) as error:
        print(f"biblio — {error}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(entrypoint())

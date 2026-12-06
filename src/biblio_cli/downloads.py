"""Téléchargement de la copie choisie et repli par édition."""

from pathlib import Path
import subprocess
import sys

import httpx
from anna.client import Client
from anna.errors import AnnaError
from anna.parsing import parse_info

from .catalogue import MD5, record_isbns, record_page


def fetch_copy(md5: str, directory: Path, env: dict[str, str]) -> int:
    result = subprocess.run(
        [sys.executable, "-m", "biblio_cli._vendor.folio", "get", md5, "-o", str(directory)], env=env
    )
    return result.returncode


def download(
    client: Client, md5: str, directory: Path, env: dict[str, str], *,
    isbn: str | None = None, ext: str | None = None, selected_format: str = "",
) -> int:
    """Essaie le MD5 choisi avant les copies vérifiées de la même édition."""
    directory = directory.expanduser().resolve()
    if not directory.is_dir():
        raise RuntimeError(f"Dossier de destination introuvable ({directory}).")

    status = fetch_copy(md5, directory, env)
    # Folio renvoie 1 quand ses sources sont épuisées. Les autres codes arrêtent le repli.
    if status != 1:
        return status

    try:
        original_page = record_page(client, md5)
    except (AnnaError, httpx.HTTPError, RuntimeError) as error:
        if isbn is None:
            raise RuntimeError(f"Impossible de lire l’ISBN de la notice. Réessaie avec --isbn. ({error})") from error
        original_page = None

    original_isbns = record_isbns(original_page.text) if original_page is not None else set()
    if isbn is None:
        if not original_isbns:
            raise RuntimeError(
                "Copie indisponible. La notice ne contient aucun ISBN pour vérifier l’édition. "
                "Relance biblio search avec le titre et l’auteur, puis choisis une autre copie."
            )
        if len(original_isbns) > 1:
            detail = ", ".join(sorted(original_isbns))
            raise RuntimeError(f"Édition ambiguë sur la notice ({detail}). Précise l’ISBN avec --isbn.")
        isbn = original_isbns.pop()
    elif original_isbns and isbn not in original_isbns:
        raise RuntimeError(f"L’ISBN {isbn} ne correspond pas à la notice choisie.")

    if not selected_format and original_page is not None:
        try:
            selected_format = parse_info(original_page.text, str(original_page.url), md5).format
        except AnnaError:
            pass

    formats = {part.strip().lower() for part in ext.split(",") if part.strip()} if ext else set()
    if selected_format:
        selected_format = selected_format.lower()
        if formats and selected_format not in formats:
            raise RuntimeError(f"Le format choisi ({selected_format}) ne correspond pas au filtre {ext}.")
        formats = {selected_format}

    print(f"Copie indisponible. Recherche d’autres copies pour l’ISBN {isbn}…", file=sys.stderr)
    candidates = client.search(isbn, ext=selected_format or ext)
    tried = {md5}
    for book in candidates:
        candidate = book.md5.lower()
        if not MD5.fullmatch(candidate) or candidate in tried:
            continue
        if formats and book.format.lower() not in formats:
            continue
        tried.add(candidate)
        try:
            # La recherche par ISBN peut renvoyer des résultats approximatifs.
            identifiers = record_isbns(record_page(client, candidate).text)
        except (AnnaError, httpx.HTTPError, RuntimeError) as error:
            print(f"ISBN non vérifiable pour {candidate} ({error})", file=sys.stderr)
            continue
        if identifiers != {isbn}:
            if isbn in identifiers:
                print(f"La notice {candidate} indique plusieurs ISBN distincts. Copie ignorée.", file=sys.stderr)
            continue
        print(f"Essai d’une copie au même ISBN · {book.title} ({candidate})", file=sys.stderr)
        status = fetch_copy(candidate, directory, env)
        if status != 1:
            return status

    format_note = f" au format {', '.join(sorted(formats))}" if formats else ""
    raise RuntimeError(f"Aucune copie vérifiée et accessible{format_note} pour l’ISBN {isbn} via les sources sans compte.")

"""Téléchargement de la copie choisie et repli par édition."""

from dataclasses import dataclass
from itertools import islice, zip_longest
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

import httpx
from anna.client import Client
from anna.errors import AnnaError
from anna.parsing import extract_links, parse_info
from bs4 import BeautifulSoup

from ._vendor.folio import publish_download, safe_name
from .catalogue import MD5, record_isbns, record_page

HTTP_ATTEMPTS = 12
HTTP_WAIT_PER_SOURCE = 95
HTTP_WAIT_BUDGET = 300
DOWNLOADS = Path.home() / "Downloads"


@dataclass(frozen=True)
class DownloadResult:
    status: int
    path: Path | None = None
    md5: str | None = None
    sha256: str | None = None
    format: str | None = None
    source_id: str | None = None


def anonymous_environment() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("ANNA_COOKIES", None)
    env.pop("AA_KEY", None)
    return env


def fetch_copy(md5: str, directory: Path, env: dict[str, str]) -> DownloadResult:
    result = subprocess.run(
        [sys.executable, "-m", "biblio_cli._vendor.folio", "get", md5, "-o", str(directory)],
        env=env, stdout=subprocess.PIPE, text=True,
    )
    if result.returncode != 0:
        return DownloadResult(result.returncode)
    path = result.stdout.rstrip("\n")
    if not path:
        raise RuntimeError("Le téléchargement terminé n’a renvoyé aucun chemin.")
    return DownloadResult(0, Path(path), md5)


def public_http_sources(client: Client, md5: str, page: httpx.Response) -> list[str]:
    """Retient les liens lents de la fiche pour ce MD5 et ce miroir."""
    soup = BeautifulSoup(page.text, "html.parser")
    origin = httpx.URL(client.base_url)
    path = re.compile(rf"/slow_download/{md5}/[0-9]+/[0-9]+/?")
    sources = []
    for link in extract_links(soup, str(page.url)):
        if link.kind != "slow":
            continue
        url = httpx.URL(link.url)
        if (
            (url.scheme, url.host, url.port) == (origin.scheme, origin.host, origin.port)
            and not url.userinfo
            and path.fullmatch(url.path)
        ):
            sources.append(link.url)
    return sources


def fetch_public_http(
    client: Client, directory: Path, records: list[tuple[str, httpx.Response, str]],
) -> DownloadResult | None:
    # Alterne les copies pour éviter qu’un fichier bloque les autres derrière ses files d’attente.
    sources = [
        [(md5, url, format_) for url in public_http_sources(client, md5, page)]
        for md5, page, format_ in records
    ]
    attempts = (source for row in zip_longest(*sources) for source in row if source is not None)
    deadline = monotonic() + HTTP_WAIT_BUDGET
    for md5, url, format_ in islice(attempts, HTTP_ATTEMPTS):
        remaining = int(deadline - monotonic())
        if remaining <= 0:
            break
        route = httpx.URL(url).path.rstrip("/").split("/", 3)[-1]
        print(f"Essai HTTP sans compte via Anna’s Archive ({md5}, route {route})…", file=sys.stderr)
        with TemporaryDirectory(prefix=".biblio-http-", dir=directory) as staging:
            try:
                result = client.download(
                    url, directory=Path(staging), expected_md5=md5,
                    max_wait=min(HTTP_WAIT_PER_SOURCE, remaining),
                )
            except (AnnaError, httpx.HTTPError) as error:
                print(f"Source HTTP indisponible ({error})", file=sys.stderr)
                continue

            downloaded = Path(result["path"])
            name = downloaded.name
            if format_ and not downloaded.suffix:
                name = f"{name}.{format_}"
            path = publish_download(downloaded, directory, safe_name(name, md5), md5)
            return DownloadResult(0, Path(path), md5)
    return None


def download(
    client: Client, md5: str, directory: Path, env: dict[str, str], *,
    isbn: str | None = None, ext: str | None = None, selected_format: str = "",
) -> DownloadResult:
    """Essaie le MD5 choisi avant les copies vérifiées de la même édition."""
    directory = directory.expanduser().resolve()
    if not directory.is_dir():
        raise RuntimeError(f"Dossier de destination introuvable ({directory}).")

    result = fetch_copy(md5, directory, env)
    # Folio renvoie 1 quand ses sources sont épuisées. Les autres codes arrêtent le repli.
    if result.status != 1:
        return result

    try:
        original_page = record_page(client, md5)
    except (AnnaError, httpx.HTTPError, RuntimeError) as error:
        if isbn is None:
            raise RuntimeError(f"Impossible de lire l’ISBN de la notice. Réessaie avec --isbn. ({error})") from error
        original_page = None

    original_isbns = record_isbns(original_page.text) if original_page is not None else set()
    if isbn and original_isbns and isbn not in original_isbns:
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

    http_records = []
    if original_page is not None and (isbn is None or original_isbns == {isbn}):
        http_records.append((md5, original_page, selected_format))

    if isbn is None:
        if len(original_isbns) != 1:
            if result := fetch_public_http(client, directory, http_records):
                return result
            if original_isbns:
                detail = ", ".join(sorted(original_isbns))
                raise RuntimeError(f"Édition ambiguë sur la notice ({detail}). Précise l’ISBN avec --isbn.")
            raise RuntimeError(
                "Copie indisponible. La notice ne contient aucun ISBN pour vérifier l’édition. "
                "Relance biblio search avec le titre et l’auteur, puis choisis une autre copie."
            )
        isbn, = original_isbns

    print(f"Copie indisponible. Recherche d’autres copies pour l’ISBN {isbn}…", file=sys.stderr)
    try:
        candidates = client.search(isbn, ext=selected_format or ext)
    except (AnnaError, httpx.HTTPError) as error:
        print(f"Recherche par ISBN indisponible ({error})", file=sys.stderr)
        candidates = []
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
            candidate_page = record_page(client, candidate)
            identifiers = record_isbns(candidate_page.text)
        except (AnnaError, httpx.HTTPError, RuntimeError) as error:
            print(f"ISBN non vérifiable pour {candidate} ({error})", file=sys.stderr)
            continue
        if identifiers != {isbn}:
            if isbn in identifiers:
                print(f"La notice {candidate} indique plusieurs ISBN distincts. Copie ignorée.", file=sys.stderr)
            continue
        print(f"Essai d’une copie au même ISBN · {book.title} ({candidate})", file=sys.stderr)
        result = fetch_copy(candidate, directory, env)
        if result.status != 1:
            return result
        http_records.append((candidate, candidate_page, book.format))

    if result := fetch_public_http(client, directory, http_records):
        return result

    format_note = f" au format {', '.join(sorted(formats))}" if formats else ""
    raise RuntimeError(f"Aucune copie vérifiée et accessible{format_note} pour l’ISBN {isbn} via les sources sans compte.")

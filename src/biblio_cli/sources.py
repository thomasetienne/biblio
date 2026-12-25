import asyncio
import os
import re
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from libgen import LibGen

from .catalogue import MD5, Book


class Unavailable(Exception):
    pass


def web_url(url):
    parsed = urlsplit(url)
    return (
        parsed.scheme in ("https", "http") and parsed.hostname and not parsed.username
    )


def parse_libgen(html, base):
    table = BeautifulSoup(html, "html.parser").select_one("#tablelibgen")
    if not table:
        if re.search(r"no (?:results|files) found|nothing found", html, re.IGNORECASE):
            return []
        raise Unavailable("table LibGen absente")
    sdk = LibGen()
    books = []
    for row in table.select("tr"):
        match = re.search(r"md5=([0-9a-f]{32})", str(row), re.IGNORECASE)
        if not match:
            continue
        # Le SDK perd le MD5. Lire la même ligne avec son parseur et conserver le hash.
        item = sdk._parse_row(row, base, False)
        if item:
            books.append(
                Book(
                    match[1],
                    item.title,
                    item.authors,
                    item.year,
                    item.language,
                    item.extension,
                    item.size,
                    "libgen",
                    references=[u for u in item.mirrors if web_url(u)],
                    added=item.timeadd,
                )
            )
    if (
        not books
        and table.select_one("td")
        and not re.search(
            r"no (?:results|files) found|nothing found", html, re.IGNORECASE
        )
    ):
        raise Unavailable("aucun MD5 lisible dans la table LibGen")
    return books


def parse_welib(html, base):
    page = BeautifulSoup(html, "html.parser")
    books = []
    for card in page.select(".book-card"):
        data = card.select_one("[data-md5][data-ext]")
        if not data or not MD5.fullmatch(data["data-md5"]):
            continue
        image = card.select_one("[data-title]")
        if not image and not card.h2:
            continue
        title = image["data-title"] if image else card.h2.get_text(strip=True)
        author = image.get("data-author", "") if image else ""
        labels = [
            span.get_text(strip=True).lstrip("· ")
            for span in card.select("span.font-semibold")
            if span.get_text(strip=True).startswith("·")
        ]
        language, year, size = (labels + [""] * 3)[:3]
        md5 = data["data-md5"].lower()
        urls = [
            urljoin(base, a["href"])
            for a in card.select('a[href^="/auto_download/"]')
            if a["href"].lower().startswith("/auto_download/" + md5 + "/")
        ]
        books.append(
            Book(
                md5,
                title,
                author,
                year,
                language,
                data["data-ext"],
                size,
                "welib",
                urls,
            )
        )
    if not books and not re.search(
        r"no (?:results|books) found", page.get_text(" ", strip=True), re.IGNORECASE
    ):
        raise Unavailable("WeLib : page sans fiches exploitables")
    return books


def zbook(item):
    ref = f"{item['id']}/{item['hash']}"
    if not re.fullmatch(r"\d+/[a-zA-Z0-9_-]+", ref):
        raise Unavailable("référence Z-Library invalide")
    return Book(
        item["md5"],
        item["title"],
        item.get("author", ""),
        item.get("year"),
        item.get("language"),
        item.get("extension"),
        item.get("filesize"),
        "zlibrary",
        references=[ref],
    )


def eapi(response):
    data = response.json()
    if not data.get("success"):
        raise Unavailable("Z-Library : " + str(data.get("error", "échec API"))[:100])
    response.raise_for_status()
    return data


def zlink(ref, timeout):
    domain = os.getenv("BIBLIO_Z_DOMAIN", "").strip()
    if not re.fullmatch(r"[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", domain):
        raise Unavailable("définir BIBLIO_Z_DOMAIN avec le domaine personnel")
    root = f"https://{domain}/eapi"
    with requests.Session() as session:

        def call(path, form=None):
            response = session.request(
                "POST" if form else "GET",
                root + path,
                data=form,
                timeout=timeout,
                allow_redirects=False,
            )
            if 300 <= response.status_code < 400:
                raise Unavailable("redirection du domaine personnel refusée")
            return eapi(response)

        user = call(
            "/user/login",
            {
                "email": os.environ["BIBLIO_Z_EMAIL"],
                "password": os.environ["BIBLIO_Z_PASSWORD"],
            },
        )["user"]
        session.cookies.set("remix_userid", str(user["id"]), domain=domain)
        session.cookies.set("remix_userkey", user["remix_userkey"], domain=domain)
        url = call(f"/book/{ref}/file")["file"]["downloadLink"]
        if not web_url(url) or not url.startswith("https://"):
            raise Unavailable("lien Z-Library invalide")
        return url


async def render(url, timeout):
    from playwright.async_api import Error, async_playwright

    async with async_playwright() as driver:
        try:
            browser = await driver.chromium.launch(headless=True)
        except Error as exc:
            raise Unavailable("Chromium indisponible") from exc
        try:
            page = await browser.new_page()
            await page.goto(url, timeout=timeout * 1000)
            await page.wait_for_selector(
                "#tablelibgen, .book-card", timeout=timeout * 1000
            )
            return await page.content()
        except Error as exc:
            raise Unavailable("page indisponible dans Chromium") from exc
        finally:
            await browser.close()


async def search_mirror(client, source, base, query, limit, config):
    if source == "zlibrary":
        response = await client.post(
            base + "/eapi/book/search", data={"message": query, "limit": limit}
        )
        items = eapi(response).get("books", [])
        for item in items:
            if not item.get("md5") and item.get("id") and item.get("hash"):
                ref = f"{item['id']}/{item['hash']}"
                if re.fullmatch(r"\d+/[a-zA-Z0-9_-]+", ref):
                    detail = await client.get(base + "/eapi/book/" + ref)
                    item.update(eapi(detail)["book"])
        books = [zbook(item) for item in items if item.get("md5")]
        if items and not books:
            raise Unavailable("Z-Library : résultats sans MD5")
        return books
    path = "/index.php" if source == "libgen" else "/search"
    params = (
        {"req": query, "res": limit, "page": 1} if source == "libgen" else {"q": query}
    )
    parser = parse_libgen if source == "libgen" else parse_welib
    response = await client.get(base + path, params=params)
    if "verify_captcha" in str(response.url) or "h-captcha" in response.text:
        raise Unavailable("hCaptcha requis")
    if config["browser"] and (
        response.status_code in (403, 429, 503)
        or "Checking your browser" in response.text
    ):
        return parser(await render(str(response.url), config["timeout"]), base)
    response.raise_for_status()
    return parser(response.text, base)


async def libgen_links(client, base, md5):
    response = await client.get(base + "/ads.php", params={"md5": md5})
    response.raise_for_status()
    page = BeautifulSoup(response.text, "html.parser")
    urls = []
    for anchor in page.select("a[href]"):
        url = urljoin(str(response.url), anchor["href"])
        if web_url(url) and (
            "get.php?" in url
            or "/ipfs/" in url
            or anchor.get_text(strip=True).lower() in {"get", "download"}
        ):
            urls.append(url)
    if not urls:
        raise Unavailable("aucun lien LibGen")
    return urls


async def resolve_z(ref, timeout):
    if not (os.getenv("BIBLIO_Z_EMAIL") and os.getenv("BIBLIO_Z_PASSWORD")):
        raise Unavailable("compte Z-Library requis")
    if not re.fullmatch(r"\d+/[a-zA-Z0-9_-]+", ref):
        raise Unavailable("référence Z-Library invalide")
    return await asyncio.to_thread(zlink, ref, timeout)

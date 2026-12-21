# Biblio

**Find books by title, author or ISBN, then retrieve verified open ebooks.** Search Open Library, Project Gutenberg and DOAB independently. Each result includes its source, edition information and access status.

[![CI](https://github.com/thomasetienne/biblio/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/thomasetienne/biblio/actions/workflows/ci.yml) · [Download](https://github.com/thomasetienne/biblio/releases/latest) · [Français](docs/README.fr.md)

## Try it

With [uv](https://docs.astral.sh/uv/) installed, try a verified EPUB from Project Gutenberg.

```bash
wheel='https://github.com/thomasetienne/biblio/releases/download/v0.8.0/biblio_cli-0.8.0-py3-none-any.whl'
demo_dir="$(mktemp -d)"
uvx --python 3.11 --from "$wheel" biblio get gutenberg:41510 --ext epub -o "$demo_dir"
```

Install Biblio to keep the command on your PATH.

```bash
uv tool install --upgrade "$wheel"
biblio search 'The Psychology of Salesmanship Atkinson'
biblio search 'Consumer Behavior and Marketing' --source doab --details
biblio search '9781941631799' --details
```

Downloads go to `~/Downloads` by default. Use `-o DIR` to change the destination. Select the `source_id` of the exact result. Gutenberg checks the individual item’s rights. DOAB uses the open download link in its catalogue, including publisher links. Open Library reports exact-edition reading and lending links where available. `biblio import` verifies and copies local ebooks you have already acquired.

```bash
biblio search 'Jane Austen' --source gutenberg --download
biblio get gutenberg:1342 --ext epub
biblio import ./my-book.pdf -o "$demo_dir"
```

## Structured results and access

`--json` retains the JSON array of books with the previous title, author, language, format, size and MD5 keys. `source_id`, `source`, `provenance`, `access`, `isbn`, `availability` and `rights` identify the edition and its access evidence. The old MD5 field is empty for new bibliographic records because the file checksum is unknown until transfer. Use `--details` for an envelope with `books` and `sources`. A cache miss or source error is listed separately from an empty successful result. A search with no books and any failed source exits nonzero. Diagnostics are on stderr.

```bash
biblio search 'Atkinson salesmanship' --details
biblio search 'Pride and Prejudice' --source gutenberg --json | jq -r '.[].source_id'
```

The `access` field describes catalogue evidence. `candidate` means Gutenberg rights and file availability are checked on selection. `open_download` identifies a DOAB download link. `metadata`, `read_online`, `borrow` and `restricted` describe notice or reader access. Exact ISBN and format constraints apply when retrieving files. A legacy MD5 requires an ISBN and Biblio will use an eligible exact open edition if unique. After successful transfer the CLI prints the path on stdout, and the format and SHA-256 on stderr. MCP returns the same information as fields.

Open Library lookups are cached for a day. Gutenberg and DOAB official indexes are refreshed after seven days and can be reused for discovery during outages. DOAB requires a current catalogue for download. Rate-limit responses set a local cooldown. `BIBLIO_CACHE_DIR` changes the cache location. `BIBLIO_USER_AGENT` can include a contact address for library API requests. Format and language metadata can be unknown. Work-level Open Library results list edition identifiers for further exact-edition searches. [Design and limits](docs/design.md) · [Gutenberg catalogue](https://www.gutenberg.org/ebooks/offline_catalogs.html) · [DOAB metadata](https://doabooks.org/en/librarians/doab-metadata) · [Open Library Read API](https://openlibrary.org/dev/docs/api/read)

## MCP and plugins

The optional `mcp` extra adds `biblio-mcp`. The Codex marketplace archive bundles a local plugin, and the HTTP template supports the existing private server configuration. [Plugin packages](docs/plugins.md) · [Setup and deployment](docs/mcp.md)

## Build and test

Python 3.11+ is required. From the repository:

```bash
uv sync --locked --extra mcp
uv run --locked --extra mcp python -m unittest discover -s tests -v
SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)" uv build --no-sources
```

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Maintained by [Thomas](https://github.com/thomasetienne).

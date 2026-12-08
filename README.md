# Biblio

**Find ebooks in Anna’s Archive and save them from your terminal.** Search by title, author, or ISBN, then select a result. Biblio tries available sources without a membership key and verifies the file against the catalogue checksum.

[![CI](https://github.com/thomasetienne/biblio/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/thomasetienne/biblio/actions/workflows/ci.yml) · [Download](https://github.com/thomasetienne/biblio/releases/latest) · [Français](docs/README.fr.md)

## Try it

With [uv](https://docs.astral.sh/uv/) installed, try a verified download of Jane Austen’s *Pride and Prejudice*. This command uses the catalogue checksum for the [Project Gutenberg edition](https://www.gutenberg.org/ebooks/1342).

```bash
wheel='https://github.com/thomasetienne/biblio/releases/download/v0.7.0/biblio_cli-0.7.0-py3-none-any.whl?download=1'
demo_dir="$(mktemp -d)"
uvx --python 3.11 --from "$wheel" biblio get 51d2b22ca12a8b470b51f543298b34c9 --ext epub -o "$demo_dir"
```

Biblio tries the available mirrors and prints the path of the verified EPUB in the temporary directory. To try the live catalogue, run this in the same shell.

```bash
uvx --python 3.11 --from "$wheel" biblio search "Pride and Prejudice Jane Austen" --ext epub --lang en --limit 5
```

The live results can include annotations and adaptations. [Share what worked or where you got stuck](https://github.com/thomasetienne/biblio/discussions/2).

## Install

Install Biblio to keep the command on your PATH.

```bash
uv tool install --upgrade "https://github.com/thomasetienne/biblio/releases/download/v0.7.0/biblio_cli-0.7.0-py3-none-any.whl?download=1"
biblio search
```

![Terminal run showing three Pride and Prejudice EPUB results and a successful download](docs/terminal-demo.png)

Downloads go to `~/Downloads` by default. Use `-o DIR` to change the destination, or `--ext epub` to narrow the results.

```bash
biblio search "Jane Austen" --ext epub --download
biblio get MD5 --isbn ISBN --ext epub
```

See the tested workflows for importing a downloaded EPUB into Calibre or Bookery and opening it in Bookokrat. [EPUB workflows](https://github.com/thomasetienne/biblio/discussions/2)

## Use search in scripts

```bash
biblio search "Pride and Prejudice Jane Austen" --ext epub --json | jq -r '.[].md5'
```

`--json` requires a query and writes a single array with `title`, `author`, `language`, `format`, `size`, and `md5`. An empty result is `[]`. Errors go to stderr and return a nonzero exit status. To choose a file interactively, run a separate search with `--download`.

## What happens when a source fails?

Biblio tries LibGen and IPFS, then the public HTTP servers listed on Anna’s Archive. A server may have a countdown. Biblio verifies the ISBN before substituting a copy and keeps the selected format when known. Use `--isbn` to specify the edition when the original record is ambiguous or has no ISBN. Biblio verifies files before saving them and adds a suffix if a name is taken. [See the design and trade-offs](docs/design.md).

Search requires a live connection. Availability depends on the active sources and public access limits. Publishing a file requires a destination with hard-link support, such as APFS or ext4.

## Use Biblio from an MCP client

The optional `mcp` extra adds `biblio-mcp`. The Codex marketplace archive bundles a ready-to-install local plugin. To host Biblio remotely, deploy the Docker image and configure a private token or ChatGPT OAuth with Google through Firebase Authentication. [Plugin packages](docs/plugins.md) · [Setup and deployment](docs/mcp.md)

## Build and test

Python 3.11+ is required. From the repository:

```bash
uv sync --locked --extra mcp
uv run --locked --extra mcp python -m unittest discover -s tests -v
SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)" uv build --no-sources
```

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Maintained by [Thomas](https://github.com/thomasetienne).

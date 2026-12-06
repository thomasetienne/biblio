# How Biblio works

Biblio is a small Python CLI for looking up an ebook in Anna’s Archive, selecting a file, and saving it without a browser session or membership key. The catalogue remains the source of search results. The local machine stores files selected by the user.

| Step | Decision | Trade-off |
| --- | --- | --- |
| Discovery | Query Anna’s Archive live | The search layout and upstream availability affect results. |
| Transfer | Try LibGen and IPFS for the selected MD5 | A catalogue hit only tells us it is indexed. A download still needs an available source. |
| Fallback | Verify the ISBN on each candidate record and preserve the selected format when known | The edition check is as good as the catalogue data. An ambiguous original record needs an explicit ISBN. |
| Save | Verify bytes in a private temporary file, then publish with an exclusive hard link | The completed file is visible atomically, and existing names are preserved. The destination must support hard links. |

`cli.py` handles terminal input and output, `catalogue.py` resolves ISBNs, and `downloads.py` coordinates retries. The integrated [Folio downloader](../THIRD_PARTY_NOTICES.md) supplies the alternative-source lookups. The test suite exercises concurrent writes, collisions, incomplete transfers, network errors, and ISBN fallback with fixtures. The release wheel is installed in a fresh environment in CI.

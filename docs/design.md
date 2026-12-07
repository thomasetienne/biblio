# How Biblio works

Biblio is a small Python CLI for looking up an ebook in Anna’s Archive, selecting a file, and saving it without a browser session or membership key. The catalogue remains the source of search results. The local machine stores files selected by the user.

| Step | Decision | Trade-off |
| --- | --- | --- |
| Discovery | Query Anna’s Archive live | The search layout and upstream availability affect results. |
| Transfer | Try LibGen and IPFS, then the public HTTP servers listed for each eligible MD5 | Biblio alternates copies between HTTP attempts and limits how long it waits for server countdowns. |
| Fallback | Verify the ISBN on each candidate record and preserve the selected format when known | The edition check is as good as the catalogue data. An ambiguous original record needs an explicit ISBN. |
| Save | Verify bytes in a private temporary file, then publish with an exclusive hard link | The completed file is visible atomically, and existing names are preserved. The destination must support hard links. |

`cli.py` handles terminal input and output, `catalogue.py` resolves ISBNs, and `downloads.py` coordinates retries. The integrated [Folio downloader](../THIRD_PARTY_NOTICES.md) handles LibGen and IPFS. The Anna’s Archive client follows public HTTP links and verifies each download against the expected MD5. Both paths use the same collision-safe publication. The test suite exercises these paths with simulated responses, and CI installs the release wheel in a fresh environment.

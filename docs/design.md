# How Biblio works

The CLI and MCP share one multi-source search and open-file retrieval path. Each provider has an independent outcome. A notice identifies a work or an edition and describes the evidence for access.

| Step | Implementation |
| --- | --- |
| Open Library | Search works. ISBN/OLID requests use the Read API and examine exact-edition availability. Similar-edition items are counted separately. Online read and borrow links are presented as such. |
| Gutenberg | Official CSV snapshot, textual titles and stable Gutenberg IDs. Verify the selected item’s RDF rights and listed EPUB URL before retrieving it. Rights statements are jurisdiction-specific. |
| DOAB | Official KBART books-with-download-URL snapshot. Select records by title, author or ISBN, distinguish electronic and print ISBNs, and use the publisher URL supplied for free full text. |
| Merge | Combine notices only on a shared unambiguous electronic ISBN. Keep source identifiers and availability evidence. Unknown language, format or size remain unknown. |
| Cache | Atomic replacement of validated snapshots; independent provider failures, stale status and HTTP 429 cooldown. A local file can survive a temporary outage. |
| Save | Verify PDF structure, EPUB ZIP integrity and package document, requested format and calculated SHA-256 before atomically publishing a local copy. Existing names are preserved. |

`source_id` identifies records and is not a file checksum. A known exact ISBN can resolve a unique open record for a legacy MD5 request. Historical helper modules are kept for compatibility tests; CLI and MCP use the independent sources. Local file import uses the same validation and save path. A user-acquired file remains subject to its own rights and access conditions.

External publisher links may lead to landing pages, restrictions or timeouts. The transfer resolves the HTTPS host, rejects non-public addresses and connects to the checked numeric address with TLS verification for the original hostname. Each redirect repeats those checks. DOAB access evidence must come from a current cache. The transfer validates actual file bytes. A failed transfer remains a failed transfer. Metadata search does not certify the text version or guarantee a download. The destination filesystem must support hard links.

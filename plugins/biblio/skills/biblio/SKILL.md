---
name: biblio
description: Search for books by title, author or ISBN and retrieve the user's selected edition with Biblio MCP.
---

# Biblio

1. Use `search_books` with the title, author or ISBN. Apply the language and format filters the user supplied.
2. Show the closest results with the available edition details. If the results include distinct plausible editions, ask the user to choose before downloading.
3. If the user asked for a download, call `download_book` with the selected `source_id` for an open-download result. Pass the exact ISBN and format when available. For online reading or a loan, provide the source link and its actual access status.
4. If the result includes a local path, report where Biblio saved the file. If it returns a job ID, call `download_status` and leave a few seconds between checks while the transfer is pending. Report the source result if the transfer fails.
5. For a remote file, share the temporary HTTPS URL. When the client supports MCP resource reads and the result includes a resource URI, use it to retrieve the verified bytes. The download URL expires after 15 minutes.

"""Prepare Railway's mounted OAuth directory and run Biblio without root privileges."""

import os
from pathlib import Path

from .mcp_server import entrypoint


def main():
    if os.getuid() == 0:
        db = os.environ.get("BIBLIO_OAUTH_DB")
        if db:
            folder = Path(db).parent
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chown(folder, 65532, 65532)
            folder.chmod(0o700)
        os.setgroups([])
        os.setgid(65532)
        os.setuid(65532)
    return entrypoint()


if __name__ == "__main__":
    raise SystemExit(main())

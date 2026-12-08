"""Build Biblio plugin archives and a local Codex marketplace."""

import argparse
import json
import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from time import gmtime
import tomllib
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
COMMON = ("assets/icon.png", "skills/biblio/SKILL.md")
NOTICES = ("LICENSE", "THIRD_PARTY_NOTICES.md")
MANIFESTS = ("plugin.json", "mcp.json")
MARKETPLACE = ".agents/plugins/marketplace.json"


def archive(source: Path, filename: Path, paths: tuple[str, ...], prefix: str):
    timestamp = gmtime(max(int(os.environ.get("SOURCE_DATE_EPOCH", 0)), 315532800))[:6]
    with ZipFile(filename, "w", ZIP_DEFLATED) as archive:
        for path in paths:
            entry = ZipInfo(f"{prefix}/{path}", timestamp)
            entry.create_system = 3
            entry.external_attr = (0o100755 if path.endswith(".sh") else 0o100644) << 16
            archive.writestr(entry, (source / path).read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
    print(filename)


def mcp_origin(value: str) -> str:
    try:
        url = urlsplit(value)
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.path != "/mcp" or url.query or url.fragment
                or url.port == 0 or any(character.isspace() for character in value)):
            raise ValueError(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Use your HTTPS server URL ending in /mcp.") from error
    return f"https://{url.netloc}"


def write_json(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--mcp-url", type=mcp_origin, help="HTTPS endpoint for the self-hosted plugin")
    args = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    if not args.wheel.is_file() or args.wheel.name != f"biblio_cli-{version}-py3-none-any.whl":
        parser.error(f"--wheel must be the built Biblio {version} wheel.")

    source = ROOT / "plugins"
    remote = source / "biblio"
    desktop = source / "biblio-desktop"
    marketplace = args.output_dir / f"biblio-marketplace-{version}"
    desktop_path = "plugins/biblio-desktop"
    plugin = marketplace / desktop_path
    desktop_files = MANIFESTS + COMMON + NOTICES + ("server/launch.sh", f"server/{args.wheel.name}")

    for folder, paths in ((remote, COMMON), (ROOT, NOTICES), (desktop, MANIFESTS + ("server/launch.sh",))):
        for path in paths:
            target = plugin / path
            target.parent.mkdir(parents=True, exist_ok=True)
            copyfile(folder / path, target)
    (plugin / "server/launch.sh").chmod(0o755)
    copyfile(args.wheel, plugin / "server" / args.wheel.name)

    catalog = marketplace / MARKETPLACE
    catalog.parent.mkdir(parents=True, exist_ok=True)
    write_json(catalog, {
        "name": "biblio-local",
        "interface": {"displayName": "Biblio"},
        "plugins": [{
            "name": "biblio-desktop",
            "source": {"source": "local", "path": f"./{desktop_path}"},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_USE"},
            "category": "Productivity",
        }],
    })

    remote_name = "biblio-mcp" if args.mcp_url else "biblio-mcp-template"
    remote_archive = args.output_dir / f"{remote_name}-{version}.zip"
    with TemporaryDirectory() as temporary:
        staged = Path(temporary)
        for path in MANIFESTS + COMMON:
            (staged / path).parent.mkdir(parents=True, exist_ok=True)
            copyfile(remote / path, staged / path)
        for path in NOTICES:
            copyfile(ROOT / path, staged / path)
        if args.mcp_url:
            config = json.loads((staged / "mcp.json").read_text(encoding="utf-8"))
            server = config["mcpServers"]["biblio"]
            server["url"] = f"{args.mcp_url}/mcp"
            auth = server["extensions"]["com.openai"]["auth"]
            for key in ("authorizationUrl", "tokenUrl", "registrationUrl", "authorizationServerBase", "resource"):
                auth[key] = auth[key].replace("https://biblio.example.com", args.mcp_url)
            write_json(staged / "mcp.json", config)
        archive(staged, remote_archive, MANIFESTS + COMMON + NOTICES, "biblio")
    archive(plugin, args.output_dir / f"biblio-desktop-plugin-{version}.zip", desktop_files, "biblio-desktop")
    archive(marketplace, args.output_dir / f"biblio-codex-marketplace-{version}.zip",
            (MARKETPLACE, *(f"{desktop_path}/{path}" for path in desktop_files)), "biblio-marketplace")
    print(marketplace)


if __name__ == "__main__":
    main()

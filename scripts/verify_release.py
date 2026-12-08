"""Compare release packages with a clean build."""

import argparse
from hashlib import sha256
from pathlib import Path
import tarfile
from zipfile import BadZipFile, ZipFile


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def source_members(path):
    """Compare paths, modes and contents independently of archive metadata."""
    result = {}
    with tarfile.open(path, 'r:gz') as archive:
        for member in archive:
            if member.name in result:
                raise ValueError(f'Duplicate archive path: {member.name}')
            if member.isdir():
                result[member.name] = ('directory', member.mode, None)
            elif member.isfile():
                with archive.extractfile(member) as stream:
                    result[member.name] = ('file', member.mode, sha256(stream.read()).hexdigest())
            else:
                raise ValueError(f'Unsupported archive member: {member.name}')
    return result


def zip_members(path):
    with ZipFile(path) as archive:
        members = archive.infolist()
        result = {entry.filename: (entry.external_attr, sha256(archive.read(entry)).hexdigest()) for entry in members}
        if len(result) != len(members):
            raise ValueError(f"Duplicate archive path in {path.name}")
        return result


def verify(published, rebuilt):
    wheel, = published.glob('*.whl')
    sdist, = published.glob('*.tar.gz')
    plugins = sorted(published.glob('*.zip'))
    assets = (wheel, sdist, *plugins)
    manifest = {}
    for line in (published / 'SHA256SUMS').read_text(encoding='ascii').splitlines():
        expected, filename = line.split(maxsplit=1)
        if filename in manifest:
            raise ValueError(f'Duplicate checksum for {filename}')
        manifest[filename] = expected
    if set(manifest) != {asset.name for asset in assets}:
        raise ValueError('SHA256SUMS must list each release package exactly once')
    for asset in assets:
        if digest(asset) != manifest[asset.name]:
            raise ValueError(f'Published bytes do not match SHA256SUMS for {asset.name}')
    if digest(rebuilt / wheel.name) != manifest[wheel.name]:
        raise ValueError(f'The rebuilt wheel differs from {wheel.name}')
    if source_members(sdist) != source_members(rebuilt / sdist.name):
        raise ValueError(f'The rebuilt source archive differs in paths, modes or contents from {sdist.name}')
    for plugin in plugins:
        if zip_members(plugin) != zip_members(rebuilt / plugin.name):
            raise ValueError(f'The rebuilt plugin archive differs from {plugin.name}')
        print(f'{plugin.name}: checksum valid, and rebuilt paths, modes and contents match')
    print(f'{wheel.name}: identical SHA-256 ({manifest[wheel.name]})')
    print(f'{sdist.name}: checksum valid, and rebuilt paths, modes and contents match')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('published', type=Path)
    parser.add_argument('rebuilt', type=Path)
    args = parser.parse_args()
    try:
        verify(args.published, args.rebuilt)
    except (OSError, ValueError, tarfile.TarError, BadZipFile) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()

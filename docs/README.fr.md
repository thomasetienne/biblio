# Biblio

[English](../README.md)

Cherche des livres dans Anna’s Archive depuis le terminal. Biblio récupère la copie choisie sans compte via LibGen ou IPFS. Il garde sur ton disque les livres que tu choisis.

## Installation et usage

Python 3.11 ou plus récent et [uv](https://docs.astral.sh/uv/) sont nécessaires pour l’installation depuis ce dépôt.

```bash
uv tool install .
biblio search
```

Depuis un wheel, utilise `uv tool install ./biblio_cli-0.2.1-py3-none-any.whl`. Les livres vont dans `~/Downloads` par défaut. Utilise `-o DOSSIER` pour choisir un autre emplacement.

```bash
biblio search "titre du livre"
biblio search "titre du livre" --ext epub --download
biblio get MD5 --isbn ISBN --ext epub
```

Après l’échec du premier téléchargement, Biblio ne tente que les copies dont la fiche déclare l’ISBN de l’édition. Il conserve le format choisi lorsqu’il le connaît. Si la fiche a zéro ou plusieurs ISBN, donne l’ISBN voulu avec `--isbn`. Le MD5 contrôle la correspondance avec le fichier du catalogue. La disponibilité des copies dépend des sources.

Chaque transfert utilise un fichier temporaire privé dans le dossier de destination. Après vérification, Biblio publie le fichier par lien physique atomique et choisit un suffixe en cas de collision. Le dossier doit être sur un système de fichiers qui prend en charge les liens physiques, comme APFS ou ext4.

## Développement

```bash
uv sync --locked
uv run --locked python -m unittest discover -s tests -v
SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)" uv build --no-sources
```

Le code applicatif est dans `src/biblio_cli`. `catalogue.py` gère les ISBN, `downloads.py` gère les tentatives et `cli.py` gère l’interface. Les tests fonctionnent hors ligne. La CI vérifie aussi l’installation du wheel construit. Voir [CONTRIBUTING.md](../CONTRIBUTING.md).

## Licence

MIT. L’attribution et la révision du code Folio intégré sont dans [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

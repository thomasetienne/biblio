# Biblio

[English](../README.md)

Cherche des livres dans Anna’s Archive depuis le terminal. Biblio récupère la copie choisie sans compte via LibGen ou IPFS. Il garde sur ton disque les livres que tu choisis.

## Installation et usage

Avec [uv](https://docs.astral.sh/uv/), essaie un téléchargement vérifié d’*Orgueil et Préjugés* de Jane Austen. Cette commande utilise l’empreinte de l’[édition du Projet Gutenberg](https://www.gutenberg.org/ebooks/1342).

```bash
wheel='https://github.com/thomasetienne/biblio/releases/download/v0.3.1/biblio_cli-0.3.1-py3-none-any.whl?download=1'
demo_dir="$(mktemp -d)"
uvx --python 3.11 --from "$wheel" biblio get 51d2b22ca12a8b470b51f543298b34c9 --ext epub -o "$demo_dir"
```

Biblio essaie les miroirs disponibles et affiche le chemin de l’EPUB vérifié dans le dossier temporaire. Pour essayer la recherche dans le catalogue en direct, lance cette commande dans le même terminal.

```bash
uvx --python 3.11 --from "$wheel" biblio search "Pride and Prejudice Jane Austen" --ext epub --lang en --limit 5
```

Les résultats peuvent inclure des éditions annotées et des adaptations. [Partage ton essai, en français ou en anglais](https://github.com/thomasetienne/biblio/discussions/2).

Pour garder la commande, installe le paquet publié. Biblio nécessite Python 3.11 ou une version plus récente.

```bash
uv tool install "https://github.com/thomasetienne/biblio/releases/download/v0.3.1/biblio_cli-0.3.1-py3-none-any.whl?download=1"
biblio search
```

Depuis un clone du dépôt, tu peux aussi lancer `uv tool install .`. Les livres vont dans `~/Downloads` par défaut. Utilise `-o DOSSIER` pour choisir un autre emplacement.

```bash
biblio search "titre du livre"
biblio search "titre du livre" --ext epub --download
biblio get MD5 --isbn ISBN --ext epub
```

Les exemples testés montrent comment importer un EPUB téléchargé dans Calibre ou Bookery et l’ouvrir dans Bookokrat. [Parcours EPUB en anglais](https://github.com/thomasetienne/biblio/discussions/2)

Pour utiliser la recherche dans un script, passe une requête et `--json`.

```bash
biblio search "Pride and Prejudice Jane Austen" --ext epub --json | jq -r '.[].md5'
```

Le résultat est un tableau JSON, vide si aucun livre ne correspond. Les erreurs sont envoyées sur stderr et donnent un code de sortie non nul. Utilise `--download` dans une recherche distincte pour choisir un fichier.

Après l’échec du premier téléchargement, Biblio ne tente que les copies dont la fiche identifie l’ISBN de l’édition. Il écarte les fiches qui déclarent plusieurs ISBN distincts. Il conserve le format choisi lorsqu’il le connaît. Si la fiche liste plusieurs ISBN, donne l’ISBN voulu avec `--isbn`. Si elle n’en liste aucun, relance une recherche avec le titre et l’auteur pour choisir une autre copie. Le MD5 contrôle la correspondance avec le fichier du catalogue. La disponibilité des copies dépend des sources.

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

# Biblio master

Fork local de Biblio v0.7.0 pour Python 3.11+. Le catalogue interroge LibGen, Z-Library et WeLib en parallèle. Le téléchargement essaie ces sources dans cet ordre, avec vérification MD5 avant publication. Les torrents ont leur propre index. Le fork fournit la CLI et le module Python `biblio_cli`.

## Installation

```sh
uv sync --python 3.11
source .venv/bin/activate
biblio sources
```

Avec pip, dans un environnement virtuel Python 3.11 ou supérieur, utiliser `python -m pip install .`.

## Commandes

```sh
biblio search "python"
biblio search "python" --lang en --ext pdf --limit 50 --json
biblio search "python" --refresh --download
biblio links "$MD5"
biblio download "$MD5" -o ./livres
biblio get "$MD5" -o ./livres
biblio download --file md5.txt -o ./livres
biblio download --resume -o ./livres
```

`MD5` désigne le hash de 32 caractères affiché par la recherche. Par défaut, toutes les langues et tous les formats sont acceptés. La limite s’applique à chaque source avant filtrage. La CLI affiche les erreurs par source sur stderr. Une recherche sans résultat renvoie le code 1.

Les fiches de même MD5 fusionnent en conservant les liens, les références et les métadonnées prioritaires. Deux fichiers de même titre avec des MD5 différents restent deux résultats. `links` résout les liens au moment de la demande. Certains liens expirent ou exigent une session. Seul le téléchargement valide le contenu.

Le fichier de lot contient un MD5 par ligne. Les doublons sont éliminés. La file SQLite conserve les tâches par dossier de destination. `--resume` réessaie les fichiers en attente ou en échec dans ce dossier, depuis le début du fichier. Les transferts terminés sont publiés sans écraser un fichier existant. Un lot avec un échec renvoie le code 1.

## Sources et configuration

Copier [mirrors.toml](src/biblio_cli/mirrors.toml) dans `~/.config/biblio/mirrors.toml` ou choisir un fichier avec `biblio --config ./miroirs.toml sources`. Les clés présentes remplacent les valeurs par défaut. Une liste vide désactive une source. `BIBLIO_CONFIG` sélectionne aussi ce fichier. `BIBLIO_HOME` déplace la base SQLite, par défaut dans `~/.cache/biblio`.

- **LibGen** utilise le parseur de `lema-libgen` 2.0.1. Le SDK omet le MD5 dans son objet Book. Biblio lit donc la ligne HTML avec le SDK et extrait le MD5 de la même ligne. Le premier miroir qui renvoie un catalogue valide gagne. Le téléchargement résout les liens des miroirs successifs avec HTTPX.
- **Z-Library** utilise directement l’eAPI. La recherche anonyme passe par `/eapi/book/search`. Une fiche incomplète peut être complétée par `/eapi/book/{id}/{hash}`. Pour le téléchargement, définir `BIBLIO_Z_EMAIL`, `BIBLIO_Z_PASSWORD` et `BIBLIO_Z_DOMAIN` dans l’environnement. Le domaine personnel est un nom d’hôte sans protocole. Les identifiants sont envoyés uniquement à ce domaine en HTTPS. Les quotas dépendent du compte. La liste publique de `/eapi/info/domains` ne suffit pas à identifier un domaine personnel.
- **WeLib** lit les fiches HTML et les liens `auto_download`. Le téléchargement par MD5 peut essayer cette route directement. Un hCaptcha est signalé comme blocage.
- **Navigateur** facultatif pour les pages HTML de vérification. Installer avec `uv sync --extra browser` puis `uv run playwright install chromium` et régler `browser = true`. La résolution d’un hCaptcha reste manuelle.

Le cache de recherche expire par défaut après 86 400 secondes. Les erreurs ne sont pas mises en cache. `--refresh` force une nouvelle requête. `workers` limite le nombre de tâches concurrentes à 4 par défaut.

## Catalogue hors ligne

```sh
biblio import catalogue.csv
biblio import catalogue.jsonl
biblio search "python" --offline
biblio import --dump ./archives
```

L’import lit un CSV avec en-tête ou un objet JSON par ligne. Seul `md5` est obligatoire. Colonnes acceptées pour la recherche et l’affichage : `title`, `authors` ou `author`, `isbn`, `year`, `language`, `format` ou `extension`, `size` ou `filesize`. La recherche locale fait une correspondance par sous-chaîne dans le titre, les auteurs, l’ISBN et le MD5.

`--dump` récupère les volumes RAR du dernier dump LibGen et reprend un volume partiel avec HTTP Range. Prévoir plusieurs gigaoctets. L’extraction et l’export des données SQL en CSV ou JSONL sont des étapes manuelles avant l’import.

## Torrents

```sh
biblio torrent --collection libgen --limit 10
biblio torrent --collection libgen
biblio torrent "$MD5"
```

La première commande indexe jusqu’à dix nouveaux fichiers `.torrent`. La deuxième poursuit avec le reste de la collection. Les entrées de `[torrents]` peuvent aussi pointer vers un dossier local de fichiers `.torrent`. Chaque correspondance fournit le hash BitTorrent v1, le chemin du fichier, la provenance et un lien magnet. La recherche couvre les MD5 présents dans les chemins des fichiers du torrent. Un fichier encapsulé dans une archive sans MD5 visible nécessite un index externe.

Biblio lit les métadonnées sans rejoindre l’essaim. **Un client BitTorrent peut partager les blocs déjà reçus pendant le téléchargement (leech) et continuer à les envoyer après la fin (seed).**

## Python

```python
import asyncio
from biblio_cli import Biblio

async def main():
    async with Biblio() as client:
        books = await client.search("python")
        print(client.errors)
        if books:
            print(await client.links(books[0].md5))
            print(await client.batch([book.md5 for book in books], "./livres"))

asyncio.run(main())
```

Les méthodes `client.import_books(path)` et `client.torrent(md5)` sont synchrones. `await client.index_torrents("libgen", limit=10)` alimente l’index. `await client.download(md5, directory)` renvoie un chemin ou lève `Unavailable` si aucun fichier ne passe la vérification.

## Vérification

```sh
uv run pytest -q
BIBLIO_LIVE=1 uv run pytest -q tests/test_biblio.py::test_live_libgen
```

Les tests locaux utilisent des réponses HTTP contrôlées. Le test réseau exige un résultat LibGen réel. Le 25 décembre 2026, les cinq miroirs ont renvoyé une page nginx ou une page de connexion. Z-Library a refusé la recherche anonyme et WeLib a demandé un hCaptcha. Le répertoire des torrents LibGen a répondu et la recherche par MD5 a fonctionné sur un fichier réel.

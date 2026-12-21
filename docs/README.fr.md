# Biblio

[English](../README.md)

Cherche des livres par titre, auteur ou ISBN dans Open Library, Project Gutenberg et DOAB. Le résultat indique la source, l’édition et l’état d’accès. Les fichiers EPUB et PDF ouverts sont contrôlés avant publication locale.

## Installation et usage

Avec [uv](https://docs.astral.sh/uv/), essaie le téléchargement de *The Psychology of Salesmanship* d’Atkinson.

```bash
wheel='https://github.com/thomasetienne/biblio/releases/download/v0.8.0/biblio_cli-0.8.0-py3-none-any.whl'
demo_dir="$(mktemp -d)"
uvx --python 3.11 --from "$wheel" biblio get gutenberg:41510 --ext epub -o "$demo_dir"
uv tool install --upgrade "$wheel"
biblio search 'Consumer Behavior and Marketing' --source doab --details
biblio search '9781941631799' --details
```

Les téléchargements vont dans `~/Downloads` par défaut. Utilise `-o DOSSIER` pour choisir un autre emplacement. La récupération exige l’identifiant `source_id` de la notice choisie. La commande `import` vérifie un EPUB ou PDF que tu as déjà acquis.

```bash
biblio search 'Jane Austen' --source gutenberg --download
biblio get gutenberg:1342 --ext epub
biblio import ./mon-livre.pdf -o "$demo_dir"
```

`--json` conserve le tableau de résultats et ajoute la provenance, l’ISBN, les droits et l’accès. `--details` inclut les états des fournisseurs. Le champ `md5` des notices reste vide jusqu’au transfert. Un résultat vide accompagné d’une panne donne un code non nul et le diagnostic apparaît sur stderr. Les index officiels Gutenberg et DOAB sont mis en cache sept jours, les notices Open Library un jour. Une copie périmée peut servir à la découverte pendant une panne, avec un statut explicite. DOAB exige un catalogue à jour pour récupérer un fichier. `BIBLIO_CACHE_DIR` définit le dossier de cache. Les limites de débit sont signalées et un délai de reprise est conservé.

Un identifiant MD5 historique requiert un ISBN exact pour chercher une édition ouverte unique. Les prêts et la lecture en ligne Open Library sont accessibles via leurs liens éditeurs. Les droits Gutenberg sont contrôlés avant le téléchargement, les liens DOAB proviennent du catalogue ouvert. Le texte intégral peut rester indisponible. Le format réel, la structure du fichier et le SHA-256 sont contrôlés. Le transfert s’effectue dans un fichier temporaire privé et la publication utilise un lien physique exclusif.

## MCP et développement

L’option `mcp` fournit `biblio-mcp`, les plugins desktop et le modèle HTTP. [Paquets des plugins](plugins.md) · [Installation MCP](mcp.md) · [Architecture](design.md)

```bash
uv sync --locked --extra mcp
uv run --locked --extra mcp python -m unittest discover -s tests -v
SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)" uv build --no-sources
```

MIT. [Attributions](../THIRD_PARTY_NOTICES.md)

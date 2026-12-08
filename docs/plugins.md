# Plugins Biblio pour OpenAI

Le paquet Biblio utilise le format Agent Plugins 1.0. `plugin.json` décrit le plugin, `mcp.json` configure la connexion et `skills/biblio/SKILL.md` décrit le parcours de recherche et de téléchargement.

## Installer Biblio Desktop

Télécharge `biblio-codex-marketplace-0.7.0.zip` depuis [GitHub Releases](https://github.com/thomasetienne/biblio/releases), puis ouvre un terminal dans le dossier où tu l’as extrait.

```sh
codex plugin marketplace add "$PWD/biblio-marketplace"
codex plugin add biblio-desktop@biblio-local
```

Le plugin lance Biblio sur ton ordinateur et enregistre les livres dans `~/Downloads`. Le lanceur utilise `uv` pour installer le wheel dans un environnement isolé. Le ZIP `biblio-desktop-plugin-0.7.0.zip` contient le même plugin sans catalogue.

Pour relier le plugin Desktop à ton propre serveur, définis `BIBLIO_MCP_URL` avec l’URL complète et `BIBLIO_TOKEN_FILE` avec le chemin du fichier de jeton. Le fichier est réservé à ton utilisateur (`chmod 600`). Tu peux également configurer le serveur dans Codex à l’aide du [guide MCP](mcp.md).

## Connecter Biblio à ChatGPT

Déploie [ton serveur MCP](mcp.md#recherche-et-téléchargement-sur-railway) avant de le connecter. Dans [Plugins](https://chatgpt.com/plugins), sélectionne **+ → Ajouter un serveur MCP personnalisé**, saisis le nom Biblio et l’URL complète du serveur HTTPS avec `/mcp`, puis choisis **OAuth**. À l’écran Biblio, utilise le mode d’autorisation configuré sur ton serveur, Google via Firebase ou le code privé.

Le parcours d’installation et de test est décrit dans la [documentation OpenAI](https://developers.openai.com/plugins/deploy/connect-chatgpt). Pour vérifier un appel dans un nouveau chat, sélectionne **@Biblio** et demande la recherche d’*Orgueil et Préjugés* en EPUB.

## Construire les paquets

```sh
uv build --python 3.12 --no-sources
python3 scripts/package_plugins.py --wheel dist/biblio_cli-0.7.0-py3-none-any.whl --output-dir dist
```

Le ZIP `biblio-mcp-template-0.7.0.zip` contient un exemple de configuration OAuth. Pour construire un ZIP prêt à utiliser avec ton serveur, passe aussi `--mcp-url https://ton-domaine.example/mcp`. Le script écrit les trois archives et un dossier `dist/biblio-marketplace-0.7.0`.

[Format du paquet](https://developers.openai.com/plugins/build/plugins) · [Plugins Desktop](https://developers.openai.com/plugins/deploy/desktop-only) · [Authentification OpenAI](https://developers.openai.com/plugins/build/auth)

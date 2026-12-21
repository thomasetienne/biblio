# Biblio MCP

Pour installer Biblio comme plugin dans Codex, voir [le catalogue local et les paquets OpenAI](plugins.md).

## Codex sur ton Mac

Depuis la racine du dépôt, installe l’option MCP et affiche le chemin absolu de la commande.

```sh
uv sync --locked --extra mcp
printf '%s\n' "$PWD/.venv/bin/biblio-mcp"
```

Dans **Réglages → Serveurs MCP**, ajoute un serveur nommé `biblio`, sélectionne **STDIO** et utilise ce chemin comme commande. Les téléchargements vont dans `~/Downloads`. Pour utiliser un autre dossier existant, passe `--output-dir` et son chemin dans les arguments du serveur.

Pour configurer également le délai d’un téléchargement, ajoute ce bloc à la configuration Codex avec le chemin absolu obtenu ci-dessus. Certains serveurs en amont demandent plusieurs minutes d’attente.

```toml
[mcp_servers.biblio]
command = "/chemin/absolu/biblio/.venv/bin/biblio-mcp"
tool_timeout_sec = 600
```

`search_books` cherche par titre, auteur ou ISBN et renvoie les notices avec `source_id`, provenance, droits, accès et états des fournisseurs. `download_book` reçoit le `source_id` choisi et, si disponibles, l’ISBN exact et le format. Un ancien MD5 requiert l’ISBN. Le résultat donne le chemin, le format, le SHA-256 et le MD5 effectivement calculés.

## Recherche à distance sur Cloud Run

Teste d’abord le transport HTTP en local. Il expose `search_books` à l’adresse `http://127.0.0.1:8080/mcp`.

```sh
uv run --locked --extra mcp biblio-mcp --transport http
```

Le `Dockerfile` lance ce même mode en écoutant le port `PORT` fourni par Cloud Run. Pour un hébergement personnel, utilise un service privé dans un projet Google Cloud avec la facturation activée et `gcloud` configuré.

```sh
gcloud run deploy biblio-mcp --source . --region europe-west1 \
  --no-allow-unauthenticated --max-instances 2
```

Depuis ton Mac, le proxy Cloud Run utilise l’identité de ton compte Google. Laisse ce processus ouvert et ajoute l’URL `http://127.0.0.1:8081/mcp` dans Codex comme serveur **Streamable HTTP**.

```sh
gcloud run services proxy biblio-mcp --region europe-west1 --port 8081
```

Après déploiement, essaie une recherche via l’endpoint distant. Elle dépend de l’accessibilité du catalogue depuis la région choisie.

## Recherche et téléchargement sur Railway

Railway détecte le `Dockerfile` à la racine du dépôt. Crée un service à partir du dépôt, génère son domaine public et conserve une seule instance. Dans les variables du service, définis `BIBLIO_REMOTE_TOKEN` à une valeur aléatoire, par exemple générée avec `openssl rand -hex 32`. Railway fournit `RAILWAY_PUBLIC_DOMAIN`. Pour un domaine personnalisé ou un autre hébergeur, renseigne `BIBLIO_PUBLIC_URL` avec l’origine HTTPS, sans `/mcp`.

Dans Codex, configure un serveur Streamable HTTP avec ton domaine Railway. Utilise une variable d’environnement locale qui contient le même jeton.

```toml
[mcp_servers.biblio_railway]
url = "https://ton-domaine.up.railway.app/mcp"
bearer_token_env_var = "BIBLIO_REMOTE_TOKEN"
```

Tu peux aussi garder **STDIO** dans les réglages de Codex et utiliser `biblio-mcp` comme relais. Donne le chemin absolu de la commande et ajoute les quatre arguments suivants, chacun dans un champ distinct. Le jeton reste dans un fichier local réservé à ton utilisateur (`chmod 600`).

```text
--connect
https://ton-domaine.up.railway.app/mcp
--token-file
/chemin/absolu/vers/le-fichier-du-jeton
```

Ce mode transmet les appels au serveur Railway. Les liens temporaires et les ressources MCP restent disponibles.

`download_book` renvoie un identifiant aussitôt. `download_status` permet au client de suivre le transfert. Une fois prêt, le résultat contient les empreintes MD5 et SHA-256, le format et une URL temporaire qui livre le fichier sous son nom d’origine. Pour les fichiers jusqu’à 8 Mio, il contient aussi une URI que les clients compatibles peuvent lire via `resources/read`. La disponibilité des octets via MCP et l’affichage d’une pièce jointe dans le chat dépendent des capacités du client.

Le serveur accepte un téléchargement à la fois, jusqu’à 32 Mio par fichier. Les résultats restent accessibles 15 minutes tant que l’instance ne redémarre pas. L’URL du fichier donne accès à quiconque la possède pendant cette fenêtre. L’endpoint MCP accepte le jeton Desktop ou un jeton OAuth valide.

### OAuth pour ChatGPT

Monte un volume Railway sur `/data` et garde le service sur une instance. Configure `BIBLIO_OAUTH_DB=/data/biblio/oauth.sqlite3` et `BIBLIO_OAUTH_LOGIN_SECRET` avec un code aléatoire distinct du jeton Desktop. Avec le Dockerfile, définis `RAILWAY_RUN_UID=0` pour laisser le lanceur préparer le dossier du volume avant de démarrer le service comme utilisateur non privilégié.

Le serveur annonce sa configuration OAuth, utilise PKCE et conserve les autorisations dans SQLite. Renseigne `BIBLIO_CHATGPT_PLUGIN_URL` avec l’URL de ta fiche Biblio pour que les demandes expirées ramènent directement au plugin.

Pour utiliser un compte Google vérifié, active Google dans **Firebase Authentication → Mode de connexion** puis ajoute le domaine Railway à **Domaines autorisés**. Dans les identifiants OAuth du projet Google Cloud, ajoute le chemin `/__/auth/handler` de ton origine Railway aux URI de redirection du client Web créé par Firebase. Configure les variables `BIBLIO_FIREBASE_PROJECT_ID`, `BIBLIO_FIREBASE_API_KEY` (clé Web Firebase) et `BIBLIO_OWNER_EMAIL`. Le formulaire vérifie le compte Google correspondant à cette adresse et sert les composants Firebase depuis la même origine. Le [parcours de connexion](plugins.md#connecter-biblio-à-chatgpt) se termine dans ChatGPT.

[MCP dans Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) · [Docker sur Railway](https://docs.railway.com/builds/dockerfiles) · [Hébergement MCP sur Cloud Run](https://docs.cloud.google.com/run/docs/host-mcp-servers) · [Proxy Cloud Run](https://docs.cloud.google.com/sdk/gcloud/reference/run/services/proxy)

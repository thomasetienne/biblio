# Historique

## 0.4.0 — 2026-12-07

- Essaie les serveurs HTTP publics d’Anna’s Archive après LibGen et IPFS, avec des tentatives et une attente bornées.
- Conserve l’ISBN et le format lors d’un changement de copie, puis contrôle le MD5 avant de publier le fichier.
- Reproduit hors ligne le cas Sennett, où seul un autre serveur de la bonne édition fournit le fichier attendu.

## 0.3.1 — 2026-12-06

- Reconnaît les ISBN-10 terminés par un `x` minuscule dans les notices et les associe à leur ISBN-13 pour le repli.
- Écarte les copies dont la notice indique plusieurs ISBN distincts lors d’un repli par édition.

## 0.3.0 — 2026-12-06

- Ajoute `biblio search --json` pour utiliser les résultats dans des scripts sans invite interactive.
- Donne une marche à suivre quand une copie est indisponible et que sa notice ne contient aucun ISBN.

## 0.2.1 — 2026-12-06

- Première release publique avec installation depuis GitHub et sommes SHA-256.
- Ajoute une démonstration vérifiée et documente les choix d’architecture et leurs limites.

## 0.2.0 — 2026-12-06

- Protège les fichiers existants, y compris les noms déjà suffixés et les destinations créées en parallèle.
- Isole les fichiers temporaires et retire les téléchargements incomplets ou non conformes.
- Conserve le format de la copie choisie lors du repli par ISBN lorsque ce format est connu.
- Ajoute une suite de tests hors ligne et une CI qui installe le wheel construit.

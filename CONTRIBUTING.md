# Contribuer à Biblio

Ouvre une issue avec la version de Biblio, le système, la commande et le résultat observé. Retire les cookies et les identifiants de tout journal partagé.

Pour une contribution, pars de `main`, exécute la suite de tests décrite dans le README et ajoute un test de régression si tu corriges un défaut. Les cas qui dépendent d’un catalogue ou d’un miroir utilisent des réponses de test. La CI peut ainsi vérifier les comportements sans dépendre de leur disponibilité.

Pour un livre bloqué, relève le MD5 sélectionné, l’ISBN demandé et le format. Si une autre voie fonctionne, vérifie l’édition et l’empreinte du fichier, puis reproduis la séquence d’échec et de récupération avec des réponses synthétiques. Le cas Sennett dans `tests/test_downloads.py` en donne un exemple. Le test doit passer sans télécharger le livre.

Les modifications de Folio doivent rester ciblées. Indique la révision source et les changements locaux dans `THIRD_PARTY_NOTICES.md` si tu mets à jour le code intégré.

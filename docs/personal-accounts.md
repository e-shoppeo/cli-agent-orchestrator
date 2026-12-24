# Profils personnels sur une machine Linux commune

Cette extension expérimentale concerne le panneau Agents de CAO Web. Elle
n'installe aucun fournisseur et ne crée aucun abonnement.

## Installation

1. Installer le projet depuis les sources selon le README, avec tmux et les CLI
   Claude Code et Codex. Pour appliquer le correctif sur un clone propre de
   f0b72c9b7f5f1d471de81e4080b96cea7fb879be, utiliser
   `git apply /chemin/cao-profils.patch` à la racine avant la compilation.
   Reconstruire le web avec `cd web && npm ci && npm run build`. Utiliser le
   serveur de cette copie et le client web recompilé.
2. Prévoir un compte Linux non privilégié et une instance privée par développeur.
   Utiliser des ports, répertoires personnels, jetons et serveurs tmux distincts.
   Le même Threadripper suffit. Utiliser un dépôt Git partagé et idéalement des
   copies de travail distinctes. Sur une copie commune, coordonner les écritures
   et vérifier les scripts et configurations que l'autre utilisateur peut modifier.
3. Définir `CAO_PERSONAL_ACCOUNTS=1` et un `CAO_AUTH_LOCAL_TOKEN` aléatoire
   unique par instance via le gestionnaire de secrets du service. Redémarrer
   CAO en mode jeton local, sans IdP. Garder le service sur la boucle locale.
   Pour un accès distant, restreindre le tunnel à son seul propriétaire.
   Le jeton donne le contrôle complet de l'instance. Ne jamais le partager.
4. Dans Agents, ouvrir « Mes comptes Claude et Codex », choisir le fournisseur
   et ajouter un alias. Exécuter la commande proposée dans un terminal privé
   du même utilisateur Linux. Pour Codex, l'autorisation par appareil doit être
   disponible. Confirmer l'identité et la facturation dans le CLI. Utiliser
   un environnement propre, sans clé API, surcharge du shell ou profil local
   remplaçant personal-specialist. Les paramètres du shell et du projet peuvent
   modifier le comportement du CLI. Tester sur un dépôt factice avant usage.
5. Choisir le profil, vérifier la spécialité, indiquer le chemin absolu du projet
   et ouvrir une session. Un sujet ambigu exige une sélection manuelle.
   Rouvrir affiche les sessions du profil et de la spécialité, tous projets
   confondus. Vérifier le dossier dans le terminal avant de continuer.

## Limites

Le serveur transmet CLAUDE_CONFIG_DIR ou CODEX_HOME au lancement tmux. Les
profils d'un même utilisateur Linux ne sont pas isolés entre eux. La commande
de statut vérifie seulement le code de sortie. Aucun basculement de forfait.
Les autres modes de lancement et agents délégués ne sont pas couverts.
Claude utilise le mode de permissions par défaut. Codex utilise un profil
cao_personal.config.toml en workspace-write sans approbation interactive.
Vérifier ces réglages avec les versions installées. Ne pas exposer de secrets
de production, de données de paiement ou de clés SSH au dossier de travail.

Les fiches .cao-team sont proposées par instruction à l'agent. Leur création,
leur exactitude et les économies de contexte ne sont pas garanties. Relire,
retirer toute donnée privée et partager via Git. Le collègue lance ensuite sa
propre session dans le projet à jour. La fiche n'est pas un historique de chat.
Le code et les messages traités par les CLI restent soumis aux fournisseurs.

Masquer garde les données sur disque. Pour révoquer un accès, arrêter les
sessions, déconnecter le CLI avec la même variable de profil, révoquer les
accès chez le fournisseur et retirer les accès Linux, Git et réseau concernés.

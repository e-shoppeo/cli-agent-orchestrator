# Supervision personnelle sur Linux

Cette extension expérimentale concerne le panneau Agents de CAO Web. Elle
n'installe aucun fournisseur et ne crée aucun abonnement.

## Installation

1. Installer le projet depuis les sources selon le README, avec tmux et les CLI
   Claude Code et Codex. Partir de la branche main du fork.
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
   CAO ne le transmet pas aux agents personnels. Un programme du même utilisateur
   Linux peut toutefois le retrouver : refuser toute commande qui le cherche.
   Pour s'en passer, commenter `CAO_AUTH_LOCAL_TOKEN` et définir
   `CAO_PERSONAL_WITHOUT_TOKEN=1` : quiconque atteint l'adresse contrôle alors
   l'instance, y compris les agents et tout autre utilisateur de la machine.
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

## Chefs : une conversation par projet

Dans **Agents → Mes chefs et mes comptes**, donner un nom et un dossier, puis parler
au chef comme à un chatbot. Le dossier peut contenir plusieurs dépôts.

- Le chef ne code pas. Il ouvre un agent par tâche (`dev-claude`, `dev-codex`), choisit
  son modèle, lui renvoie la suite, et note demandes et décisions dans la mémoire CAO.
- Trois allers-retours au plus par tâche. Les agents ne lancent pas d'autres agents.
- Le message automatique (2 h par défaut) se modifie sur la page du chef. Il n'est envoyé
  que si le chef est ouvert et inoccupé.
- Rouvrir un chef garde son profil `chef-<nom>`, modifiable dans Profiles.
- Les pull requests se demandent au chef.

Chaque agent reçoit le compte connecté le moins occupé. Les clés API ne servent que
si tous les forfaits Claude sont épuisés, dans l'ordre `api-1`, `api-2`, `api-3`...
Une conversation ne passe jamais d'un compte à l'autre : le chef en ouvre une neuve et
relit la mémoire, un agent arrêté est remplacé par un nouveau dans le même dossier.
Le chef revient au forfait dès qu'il est disponible.

Claude utilise son mode `auto`. **Codex tourne sans bac à sable ni approbation.** Les
dossiers ouverts sont acceptés comme fiables sans question : n'y mettre que des dépôts
de confiance.

| Variable | Rôle |
| --- | --- |
| `CAO_GIT_NAME`, `CAO_GIT_EMAIL` | identité des commits si Git n'en a pas |
| `ANTHROPIC_DEFAULT_SONNET_MODEL` (ou `OPUS`, `FABLE`) | version exacte du modèle |
| `CAO_MEMORY_COMPILE_MODE=append` | mémoire sans appel d'IA (conseillé : sinon deux appels par note) |

## Limites

Le serveur transmet CLAUDE_CONFIG_DIR ou CODEX_HOME au lancement tmux. Les
profils d'un même utilisateur Linux ne sont pas isolés entre eux : la séparation
porte sur la connexion et le forfait. Sans chef, le compte ne change pas seul.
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

## Superviseur personnel

Pour un seul opérateur, lancer **une seule instance CAO** avec un seul
jeton local. Ouvrir Agents → Mes comptes Claude et Codex. Créer un alias par
abonnement Claude (1 à 8) et au moins un alias Codex. Après chaque ajout, suivre
« Connexion ou retrait » avec le CLI officiel. Chaque profil garde sa propre
connexion et consomme son propre forfait. Le panneau affiche le compte connecté.
Deux profils connectés au même abonnement sont signalés et leur lancement refusé.

Dans **Superviseur**, tous les comptes Claude connectés participent, sauf ceux
que l'on décoche. Les mots-clés proposent le sujet, modifiable avant lancement.
Les sujets PSP, Shopify, routage et CMS sont répartis dans cet ordre entre les
comptes : un compte les prend tous, deux comptes se les partagent, quatre en
prennent un chacun. Un seul Claude développe par tâche. Le superviseur
est un programme Python, sans appel de modèle pour router ou vérifier les étapes.

1. Saisir la tâche, la racine absolue d'un dépôt Git propre sur une branche
   et une commande de test. Utiliser une copie de travail de confiance sans
   données de production. Les tests exécutent du code local sous votre identité.
2. Le développeur prépare les modifications dans l'index. Accepter les demandes
   de permission nécessaires dans le terminal (attente maximale : 4 heures,
   hors des 20 minutes de travail par passage). La supervision refuse les
   fichiers hors index. Le bouton d'arrêt bloque les étapes suivantes mais
   ne tue pas une commande en cours. Vérifier les terminaux après un arrêt.
3. Les tests doivent réussir pour lancer la revue. Codex reçoit la tâche et
   examine le diff indexé avec un profil en lecture seule. Il doit rendre une
   décision JSON liée à la version testée. Une demande de révision retourne
   dans la même session Claude. Trois passages au total, tests échoués compris.
4. Après approbation, relire le diff puis cliquer sur **Créer le commit local**.
   Le serveur vérifie la branche, HEAD et l'index et appelle git commit.
   Aucun push. Ne pas modifier le dépôt en parallèle. Les hooks Git restent
   actifs (10 minutes maximum). Un hook qui modifie le commit est signalé après sa création.
5. Pour une nouvelle tâche dans le même dépôt, le même sujet et le même
   profil, choisir une session Claude encore ouverte après validation.
   Le contexte Codex repart à neuf pour chaque tâche. Les cycles sont en
   mémoire (40 maximum, un processus serveur). Un redémarrage perd ce suivi.
   Les terminaux tmux peuvent subsister et se ferment depuis Agents.

## Relais facultatif vers les crédits API

Les [crédits mensuels](https://support.claude.com/en/articles/17154008)
sont associés à l'organisation Console liée à chaque plan. Les clés d'une
organisation partagent son solde. Ne configurer qu'une clé par organisation
dont vous êtes autorisé à utiliser les crédits. Vérifier les conditions, le
solde, la facturation et les limites dans la Console. Pour éviter des frais,
ne pas activer les recharges automatiques, ne pas avoir d'autres crédits
payants ni de facturation sur facture. Désactiver aussi l'utilisation
supplémentaire payante des abonnements si elle ne doit pas servir.

Les secrets se configurent **dans un terminal privé** du même utilisateur,
avec le même CAO_HOME_DIR et le Python du serveur. Chaque commande remplace le
contenu de son emplacement. La saisie est masquée. Ne jamais mettre une clé
dans Git, dans le chat ou dans le nom du profil.

```bash
uv run python -m cli_agent_orchestrator.services.personal_credits api-1
# Facultatif, pour d'autres organisations : api-2, api-3, api-4...
uv run python -m cli_agent_orchestrator.services.personal_credits api-2
```

Le dossier personal-api est privé (700) et les fichiers sont en clair (600).
Les programmes qui s'exécutent sous le même utilisateur peuvent les lire.
Utiliser uniquement sur un hôte privé avec du code et des agents de confiance.
Révoquer la clé chez Anthropic et retirer le fichier pour supprimer un accès.

Dans le volet Relais API, installer le compteur sur chacun des profils
Claude et redémarrer les sessions. Cela ajoute une commande statusLine dans
chaque settings.json sans écraser une barre déjà configurée. Si une barre
existe, conserver la configuration existante et laisser le relais désactivé
ou intégrer manuellement le script personal_usage.py à cette barre en lui
passant le répertoire du profil en argument et les mêmes données JSON sur
l'entrée standard. Le compteur ne conserve que les pourcentages, les dates de
réinitialisation et l'heure du relevé. Ces données peuvent être absentes,
arrondies ou en retard. Ce sont des indications locales, pas un relevé de
facturation. Le CLI doit avoir reçu une réponse pour alimenter le compteur.

Cocher les connecteurs dans l'ordre souhaité pour cette tâche. **Avant chaque
passage de développement**, si tous les profils cochés signalent 100 % sur une fenêtre
encore active, le logiciel propose le travail à Sonnet par claude -p avec la
clé choisie. Sans ce double signal, le profil interactif sélectionné reste
utilisé. Il n'y a pas de migration en pleine réponse, ni de copie de l'historique
privé. Si le quota s'épuise en cours de tâche, il peut être nécessaire de
vérifier le travail partiel et de relancer. Le mode API travaille sur les fichiers
suivis et laisse les nouveaux fichiers à examiner manuellement. Il n'a pas
d'outil shell. Les demandes API utilisent des répertoires de configuration
temporaires et un budget estimatif de 2 USD par invocation par défaut.
Le [plafond du CLI](https://code.claude.com/docs/en/cli-reference) est une
estimation qui peut être dépassée. Il ne garantit pas la gratuité.

Le relais ne poursuit vers la clé suivante que sur un refus explicite de
solde insuffisant reconnu avec coût nul. Après une erreur de débit, de budget,
de réseau ou une réponse inconnue, il s'arrête. Les limites des services
s'appliquent. Aucun relais API pour Codex.

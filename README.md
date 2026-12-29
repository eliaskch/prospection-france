# Prospection France

Un outil de prospection par email pour les indépendants et les petites entreprises en France. Il tourne sur ta propre machine, et par défaut rien ne part sans ton accord.

## Ce qu'il fait

- **Trouve des entreprises** partout en France avec OpenStreetMap, gratuitement : cabinets dentaires, centres de congrès, fabricants, domaines viticoles, artisans…
- **Lit leur site** et repère ceux qui ont vieilli : pas adaptés au téléphone, sans https, technique dépassée.
- **Cherche la bonne adresse** et la vérifie avant tout envoi.
- **Prépare un email court** pour chaque entreprise, dans ton style.
- **Envoie après ta validation**, depuis ta boîte mail, avec ta signature et un rythme progressif.
- **Suit les réponses** et arrête d'écrire à toute personne qui le demande.

L'interface est entièrement en français.

## Le CRM

Avec la variable d'environnement `DBVISION=1`, le tableau de bord devient un vrai CRM pour créateur de sites web : emails et appels du jour, prospects, congrès à suivre, opportunités, projets, paiements, tâches, partenaires, demandes d'avis et assistant vocal. L'écran complet de Sellbird reste accessible dans les réglages.

- **Un seul expéditeur** : un email validé entre dans la file d'envoi, et part au rythme de ta boîte.
- **Recherche automatique** : Antigravity cherche, le logiciel vérifie sur les sites officiels. Éteinte par défaut.
- **Chaque nuit** : `scripts/nuit.sh` sauvegarde les données puis lance la recherche si elle est activée. À programmer avec un minuteur systemd.

Le CRM a été écrit par DB Vision, puis adapté à la création de sites web par EK Development. Les textes, objectifs et étapes se changent dans [`dbvision/library.py`](dbvision/library.py).

## Installation

Il faut Python 3.11 ou plus, une boîte mail, et un abonnement Claude (avec Claude Code), ChatGPT (avec Codex) ou Google (avec Antigravity, sous Linux).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
sellbird setup
sellbird dashboard
```

Pour l'interface en français, ajoute dans `sellbird.local.yaml` :

```yaml
dashboard:
  language: fr
writer:
  language: French
compliance:
  opt_out_line: "Pas intéressé ? Répondez-moi simplement et je ne vous écrirai plus."
  data_source_line: "J'ai trouvé vos coordonnées à partir d'informations publiques, dont le site de votre entreprise. Vous pouvez me demander de les consulter, de les corriger ou de les supprimer."
```

La documentation détaillée est dans [`docs/`](docs/) (en anglais).

## Utiliser Antigravity

Sous Linux, installe `agy` (le programme officiel de Google) et `bubblewrap`, puis connecte un compte Google réservé à l'outil :

```bash
mkdir -p ~/.sellbird-agy
HOME=~/.sellbird-agy agy login --no-browser
```

Ajoute ensuite dans `sellbird.local.yaml` :

```yaml
brain:
  provider: antigravity
```

Chaque appel tourne dans un bac à sable, sans accès à tes fichiers ni aux commandes. La recherche web de Google ne peut pas être bloquée : l'outil demande seulement au modèle de ne pas s'en servir. Vérifie que les conditions de Google conviennent à ton usage.

## Règles françaises

L'outil aide à respecter les règles de la prospection entre professionnels (article L34-5 du CPCE et RGPD) :

- une phrase pour ne plus recevoir d'emails, sous chaque message ;
- l'origine des coordonnées, indiquée aux personnes nommées dès le premier email ;
- une liste des personnes à ne plus jamais contacter ;
- aucune adresse postale demandée ; une ligne facultative pour le SIREN et le RCS.

Tu restes responsable de tes envois. Voir les [conseils de la CNIL](https://www.cnil.fr/fr/la-prospection-commerciale-par-courrier-electronique-sms-mms-et-automate-dappel). Ce n'est pas un avis juridique.

## Licence

[AGPL-3.0](LICENSE). Les auteurs et l'origine du code sont indiqués dans [NOTICE](NOTICE).

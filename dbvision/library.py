"""Le savoir commercial d'EK Development : catégories, emails, scripts, objections.

Le ton des emails est celui validé par Elias : se présenter, proposer un site, une
question simple. Jamais de reproche sur le site actuel, jamais de leçon. Tout se
modifie dans Textes et Réglages (copie en base) : ce fichier ne contient que les
valeurs de départ. Pas de tiret long ni de point d'exclamation : Sellbird les refuse.
"""

# clé: (libellé, priorité, récurrence /20, potentiel /15, groupe du quota quotidien)
CATEGORIES = {
    "dentiste": ("Cabinet dentaire", 1, 14, 10, "sante"),
    "organisateur": ("Organisateur de congrès", 1, 18, 15, "congres"),
    "lieu": ("Centre de congrès ou lieu", 1, 14, 14, "congres"),
    "industrie": ("Fabricant ou industrie", 1, 12, 14, "entreprises"),
    "entreprise": ("Entreprise", 1, 11, 12, "entreprises"),
    "exposant": ("Exposant", 2, 10, 10, "entreprises"),
    "sponsor": ("Sponsor", 2, 10, 11, "entreprises"),
    "domaine": ("Domaine viticole", 1, 13, 10, "vins"),
    "agence_com": ("Agence de communication", 2, 18, 11, "partenaires"),
    "agence_evenementielle": ("Agence événementielle", 2, 17, 11, "partenaires"),
}
GROUPS = {"sante": "Cabinets dentaires", "congres": "Congrès et lieux", "entreprises": "Entreprises et industrie",
          "vins": "Domaines viticoles", "partenaires": "Agences partenaires"}
# Une catégorie inconnue prend les textes de celle-ci.
FALLBACK = "entreprise"

# Les métiers choisis dans la recherche de Sellbird : la catégorie est alors certaine.
INDUSTRIES = {"cabinet dentaire": "dentiste", "dentist": "dentiste", "centre de congrès": "lieu", "conference_centre": "lieu",
              "exhibition_centre": "lieu", "events_venue": "lieu", "fabricant": "industrie", "window_construction": "industrie",
              "metal_construction": "industrie", "winery": "domaine", "domaine viticole": "domaine", "company": "entreprise",
              "entreprise": "entreprise"}
# Mots qui suggèrent une catégorie (à confirmer). Le premier trouvé gagne.
CATEGORY_HINTS = [
    ("dentiste", ("dentaire", "dentiste", "orthodont", "implantolog")),
    ("agence_evenementielle", ("agence événementielle", "agence evenementielle", "agence d'événement", "événementiel corporate", "event agency")),
    ("organisateur", ("organisateur de congrès", "organisation de congrès", "organisateur de salon", "société savante", "fédération", "congress organi")),
    ("lieu", ("palais des congrès", "parc des expositions", "centre de congrès", "centre des congrès", "lieu événementiel", "conference_centre", "exhibition_centre", "events_venue")),
    ("agence_com", ("agence de communication", "relations publiques", "relations presse", "agence de publicité")),
    ("domaine", ("viticole", "vigneron", "winery", "domaine viti", "vins d'alsace")),
    ("industrie", ("fabricant", "industrie", "usine", "métallerie", "chaudronnerie", "menuiserie", "window_construction", "metal_construction")),
]

SIGN = "\n\nBien cordialement,\n\n{signature}"
HELLO = "Bonjour {prenom},\n\nJe m'appelle Elias Koch, je suis développeur web et j'ai créé EK Development. "

# {proposition} : « refaire » ou « créer » selon que la fiche a un site ou non.
# "alt" remplace le texte principal quand {evenement} ou {contexte} manque :
# on n'invente jamais un nom d'événement ou un contexte.
TEMPLATES = {
    "dentiste": {
        "label": "Cabinet dentaire", "subject": "le site internet de votre cabinet",
        "body": HELLO + "Je crée des sites internet pour les cabinets et les entreprises.\n\n{proposition} Il peut présenter votre équipe, vos soins et vos horaires, avec un lien vers votre prise de rendez-vous.\n\nSeriez-vous disponible pour en parler ? Le devis est gratuit et sans engagement." + SIGN},
    "organisateur": {
        "label": "Organisateur de congrès", "subject": "le site de {evenement}",
        "body": HELLO + "Je crée des sites internet pour les entreprises et les événements.\n\nJe vous écris au sujet de « {evenement} ». Je peux créer le site de votre prochaine édition : programme, intervenants, inscriptions et partenaires.\n\nEst-ce vous qui vous occupez du site ? Le devis est gratuit et sans engagement." + SIGN,
        "alt_subject": "le site de votre congrès",
        "alt_body": HELLO + "Je crée des sites internet pour les entreprises et les événements.\n\nJe peux créer le site de votre prochain congrès : programme, intervenants, inscriptions et partenaires.\n\nEst-ce vous qui vous occupez du site ? Le devis est gratuit et sans engagement." + SIGN},
    "lieu": {
        "label": "Centre de congrès ou lieu", "subject": "le site de {entreprise}",
        "body": HELLO + "Je crée des sites internet pour les entreprises et les lieux d'événements.\n\n{proposition} Il peut présenter vos salles, leurs capacités et vos services, avec une demande de disponibilité en ligne.\n\nSeriez-vous disponible pour en parler ? Le devis est gratuit et sans engagement." + SIGN},
    "industrie": {
        "label": "Fabricant ou industrie", "subject": "proposition pour votre site internet",
        "body": HELLO + "Je crée des sites internet pour les entreprises.\n\n{proposition} Il peut présenter votre savoir-faire, vos produits et vos réalisations, avec une demande de devis en ligne.\n\nSeriez-vous disponible pour en parler ? Le devis est gratuit et sans engagement." + SIGN},
    "entreprise": {
        "label": "Entreprise", "subject": "votre site internet",
        "body": HELLO + "Je crée des sites internet pour les entreprises.\n\n{proposition}\n\nSeriez-vous disponible pour en parler ? Le devis est gratuit et sans engagement." + SIGN},
    "exposant": {
        "label": "Exposant", "subject": "votre site internet avant {evenement}",
        "body": HELLO + "Je crée des sites internet pour les entreprises.\n\nVous participez à « {evenement} » et je peux créer votre nouveau site, ou une page dédiée à votre présence sur le salon.\n\nSeriez-vous disponible pour en parler ? Le devis est gratuit et sans engagement." + SIGN,
        "alt_subject": "votre site internet avant vos prochains salons",
        "alt_body": HELLO + "Je crée des sites internet pour les entreprises.\n\nJe peux créer votre nouveau site, ou une page dédiée à votre présence sur vos prochains salons.\n\nSeriez-vous disponible pour en parler ? Le devis est gratuit et sans engagement." + SIGN},
    "sponsor": {
        "label": "Sponsor", "subject": "une page pour votre partenariat avec {evenement}",
        "body": HELLO + "Je crée des sites internet pour les entreprises.\n\nVous êtes partenaire de « {evenement} » et je peux créer une page qui présente ce partenariat, ou votre nouveau site internet.\n\nSeriez-vous disponible pour en parler ? Le devis est gratuit et sans engagement." + SIGN,
        "alt_subject": "une page pour vos partenariats",
        "alt_body": HELLO + "Je crée des sites internet pour les entreprises.\n\nJe peux créer une page qui présente vos partenariats, ou votre nouveau site internet.\n\nSeriez-vous disponible pour en parler ? Le devis est gratuit et sans engagement." + SIGN},
    "domaine": {
        "label": "Domaine viticole", "subject": "le site internet de votre domaine",
        "body": HELLO + "Je crée des sites internet pour les entreprises et les domaines.\n\n{proposition} Il peut présenter vos vins, votre histoire et vos visites, avec une boutique en ligne si vous le souhaitez.\n\nSeriez-vous disponible pour en parler ? Le devis est gratuit et sans engagement." + SIGN},
    "agence_com": {
        "label": "Agence de communication", "subject": "développement de sites pour vos clients",
        "body": HELLO + "Je développe des sites et des applications web.\n\nJe peux réaliser les sites de vos clients à partir de vos maquettes, sous votre nom si vous le souhaitez, ou vous aider quand vous avez trop de projets en même temps.\n\nConfiez-vous parfois le développement à l'extérieur ?" + SIGN},
    "agence_evenementielle": {
        "label": "Agence événementielle", "subject": "les sites de vos événements",
        "body": HELLO + "Je crée des sites internet pour les entreprises et les événements.\n\nJe peux réaliser les sites de vos événements : programme, inscriptions et partenaires, sous votre nom si vous le souhaitez.\n\nConfiez-vous parfois ces sites à l'extérieur ?" + SIGN},
    "relance_1": {
        "label": "Première relance (J+7)", "subject": "votre projet de site internet",
        "body": "Bonjour {prenom},\n\nJe vous ai écrit la semaine dernière pour vous proposer de travailler sur votre site internet.\n\nJe peux vous préparer un devis gratuit, simplement à partir d'un court échange sur ce que vous souhaitez.\n\nEst-ce un sujet pour vous en ce moment ?" + SIGN},
    "relance_2": {
        "label": "Dernière relance (J+21)", "subject": "votre site internet, dernier message",
        "body": "Bonjour {prenom},\n\nC'est mon dernier message, je n'insisterai pas.\n\nSi vous souhaitez un jour créer ou refaire votre site internet, vous pouvez me répondre ici, je serai là." + SIGN},
    "apres_appel": {
        "label": "Après un appel", "subject": "suite à notre échange",
        "body": "Bonjour {prenom},\n\nMerci pour notre échange au téléphone.\n\nComme convenu, je vous écris au sujet de votre site internet et de {contexte}.\n\nDites-moi quand vous êtes disponible pour en parler, et je vous prépare un devis gratuit et sans engagement." + SIGN,
        "alt_subject": "suite à notre échange",
        "alt_body": "Bonjour {prenom},\n\nMerci pour notre échange au téléphone.\n\nComme convenu, je vous écris au sujet de votre site internet.\n\nDites-moi quand vous êtes disponible pour en parler, et je vous prépare un devis gratuit et sans engagement." + SIGN},
}
PROPOSITION = {True: "J'ai visité votre site et je souhaitais vous proposer d'en créer un nouveau.",
               False: "Je souhaitais vous proposer de créer votre site internet."}

_HELLO = "Bonjour, Elias Koch, je suis développeur web, je crée des sites internet pour "
_DEVIS = "Un devis gratuit et sans engagement"
SCRIPTS = {
    "dentiste": {
        "script": _HELLO + "les cabinets et les entreprises.\n\nJe vous appelle au sujet du site de votre cabinet. Je propose de créer un site clair, avec votre équipe, vos soins, vos horaires et un lien vers votre prise de rendez-vous.\n\nEst-ce que c'est vous qui vous occupez du site, ou plutôt le docteur ?",
        "arguments": ["Les patients trouvent vite les horaires, l'adresse et la prise de rendez-vous", "Un site agréable à lire sur téléphone", _DEVIS],
        "questions": ["Qui s'occupe du site au cabinet ?", "Utilisez-vous déjà la prise de rendez-vous en ligne ?", "Qu'est-ce que vos patients vous demandent le plus souvent au téléphone ?", "Quel est le meilleur moment pour rappeler ?"],
        "goal": "Savoir qui décide et obtenir un court rendez-vous hors des heures de soins."},
    "organisateur": {
        "script": _HELLO + "les entreprises et les événements.\n\n[[Je vous appelle au sujet de « {evenement} ».\n\n]]Je crée des sites de congrès : programme, intervenants, inscriptions, partenaires.\n\nEst-ce que le site de votre prochaine édition est déjà prévu ?",
        "arguments": ["Le programme et les intervenants se mettent à jour facilement", "Vos partenaires sont mis en avant", "Le site peut resservir à chaque édition"],
        "questions": ["Qui s'occupe du site du congrès ?", "Comment gérez-vous les inscriptions aujourd'hui ?", "Quand choisissez-vous vos prestataires ?", "Quand le site doit-il être en ligne ?"],
        "goal": "Connaître la date de choix du prestataire et obtenir un échange avec la personne qui décide."},
    "lieu": {
        "script": _HELLO + "les entreprises et les lieux d'événements.\n\nJe propose de créer un site qui présente vos salles, leurs capacités et vos services, avec une demande de disponibilité en ligne.\n\nEst-ce que vous avez un projet de ce côté dans les prochains mois ?",
        "arguments": ["Les organisateurs voient tout de suite si le lieu leur convient", "Des demandes plus complètes, donc des réponses plus rapides", _DEVIS],
        "questions": ["Qui s'occupe de votre site ?", "Comment recevez-vous les demandes aujourd'hui ?", "Passez-vous par des appels d'offres ?", "Travaillez-vous déjà avec un prestataire web ?"],
        "goal": "Trouver la personne qui s'occupe du site et connaître la façon de choisir un prestataire."},
    "industrie": {
        "script": _HELLO + "les entreprises.\n\n[[J'ai vu votre actualité : {contexte}.\n\n]]Je propose de créer un site qui présente votre savoir-faire, vos produits et vos réalisations, avec une demande de devis en ligne.\n\nEst-ce un sujet pour vous cette année ?",
        "arguments": ["Vos clients et vos futurs salariés voient ce que vous savez faire", "Des demandes de devis déjà précises", _DEVIS],
        "questions": ["Qui s'occupe de votre site ?", "Vos clients vous trouvent-ils par le site ou par le bouche-à-oreille ?", "Avez-vous besoin de plusieurs langues ?", "Recrutez-vous en ce moment ?"],
        "goal": "Identifier un vrai besoin et obtenir un rendez-vous avec la direction."},
    "entreprise": {
        "script": _HELLO + "les entreprises.\n\n[[J'ai vu votre actualité : {contexte}.\n\n]]Je vous appelle pour savoir si vous aviez un projet de site internet, une création ou une refonte, dans les prochains mois.",
        "arguments": ["Un site fait pour votre activité, pas un modèle tout prêt", "Le nom de domaine et les contenus sont à votre nom", _DEVIS],
        "questions": ["Qui s'occupe de votre site ?", "À quoi vous sert-il aujourd'hui ?", "Qu'aimeriez-vous qu'il fasse en plus ?", "Avez-vous une date en tête ?"],
        "goal": "Identifier un projet réel et obtenir un rendez-vous."},
    "exposant": {
        "script": _HELLO + "les entreprises.\n\n[[Je vous appelle au sujet de votre présence à « {evenement} ».\n\n]]Je peux créer votre nouveau site, ou une page dédiée à votre présence sur le salon.\n\nEst-ce que quelque chose est déjà prévu ?",
        "arguments": ["Une adresse simple à donner sur le stand", "Les visiteurs retrouvent vos produits après le salon", _DEVIS],
        "questions": ["Que présentez-vous sur ce salon ?", "Où envoyez-vous les visiteurs après le stand ?", "Qui s'occupe de votre site ?"],
        "goal": "Identifier un besoin avant ou après le salon."},
    "sponsor": {
        "script": _HELLO + "les entreprises.\n\n[[Je vous appelle au sujet de votre partenariat avec « {evenement} ».\n\n]]Je peux créer une page qui présente ce partenariat, ou votre nouveau site.\n\nEst-ce que quelque chose est déjà prévu ?",
        "arguments": ["Votre engagement reste visible après l'événement", "Une page simple, prête à temps", _DEVIS],
        "questions": ["Comment parlez-vous de ce partenariat aujourd'hui ?", "Qui s'occupe de votre site ?", "Avez-vous d'autres événements prévus ?"],
        "goal": "Identifier un besoin lié au partenariat ou au site."},
    "domaine": {
        "script": _HELLO + "les entreprises et les domaines.\n\nJe propose de créer un site qui présente vos vins, votre histoire et vos visites, avec une boutique en ligne si vous le souhaitez.\n\nVendez-vous déjà en ligne ?",
        "arguments": ["Vos clients retrouvent vos vins après une visite au domaine", "Les visites et dégustations se réservent plus facilement", _DEVIS],
        "questions": ["Vendez-vous déjà en ligne ?", "Recevez-vous des visiteurs au domaine ?", "Avez-vous des clients à l'étranger ?", "Quel est le bon moment, hors vendanges ?"],
        "goal": "Savoir si la vente en ligne ou les visites les intéressent, et prendre rendez-vous."},
    "agence_com": {
        "script": "Bonjour, Elias Koch, je suis développeur web.\n\nJe développe des sites et des applications pour les agences, à partir de leurs maquettes, et sous leur nom si elles le souhaitent.\n\nConfiez-vous parfois le développement à l'extérieur ?",
        "arguments": ["Vous gardez la relation avec votre client", "Du renfort seulement quand vous en avez besoin", "Possibilité de travailler sous votre nom"],
        "questions": ["Qui développe vos sites aujourd'hui ?", "Quels outils utilisez-vous ?", "Avez-vous des projets en attente ?"],
        "goal": "Être le renfort de développement de l'agence."},
    "agence_evenementielle": {
        "script": "Bonjour, Elias Koch, je suis développeur web.\n\nJe crée les sites des événements : programme, inscriptions, partenaires. Je peux travailler sous votre nom.\n\nConfiez-vous parfois ces sites à l'extérieur ?",
        "arguments": ["Un service de plus pour vos clients", "Vous gardez la relation avec votre client", "Un modèle peut resservir d'un événement à l'autre"],
        "questions": ["Vos clients vous demandent-ils un site pour leurs événements ?", "Qui s'en occupe aujourd'hui ?", "Quels sont vos prochains événements ?"],
        "goal": "Devenir le prestataire web de l'agence."},
}

OBJECTIONS = [
    ["Nous avons déjà un site.", "Oui, je l'ai vu. Je vous appelle justement pour savoir s'il vous convient encore, ou si vous aimeriez qu'il fasse autre chose. Qu'est-ce que vous changeriez en premier ?"],
    ["Nous avons déjà un prestataire.", "Très bien. Si vous en êtes satisfaits, il n'y a aucune raison de changer. Je peux vous laisser mes coordonnées pour un second devis le jour où vous en aurez besoin."],
    ["Combien ça coûte ?", "Cela dépend du nombre de pages et de ce que le site doit faire. Je vous prépare un devis gratuit, détaillé ligne par ligne, et vous retirez ce qui n'est pas essentiel. Aviez-vous un budget en tête ?"],
    ["C'est trop cher.", "Je comprends. On peut commencer par l'essentiel, puis ajouter le reste plus tard. Quelle est la partie la plus importante pour vous ?"],
    ["Wix coûte quelques euros par mois.", "C'est une bonne solution pour démarrer. Un site sur mesure est utile quand vous voulez quelque chose de précis, et il vous appartient. Qu'attendez-vous surtout de votre site ?"],
    ["J'ai peur de perdre mon référencement.", "C'est une vraie question. Je prépare le nouveau site sur une adresse à part et je redirige les anciennes pages au moment de la mise en ligne. Quelles pages comptent le plus pour vous ?"],
    ["Pouvez-vous garantir la première place sur Google ?", "Non, personne ne peut le promettre honnêtement. Je peux vous livrer un site rapide et bien construit, puis regarder les résultats avec vous."],
    ["Je n'ai pas le temps.", "Je comprends. Un premier échange dure quinze minutes, et ensuite j'ai surtout besoin de vos textes et de vos validations. Quand serait-ce plus calme pour vous ?"],
    ["Ce n'est pas la priorité cette année.", "D'accord. Un devis gratuit vous donnera au moins un prix et un délai pour décider plus tard. Quand voulez-vous que je vous rappelle ?"],
    ["Nos clients viennent par le bouche-à-oreille.", "C'est la meilleure publicité. Souvent, les gens regardent quand même le site avant d'appeler. Que voient-ils quand ils tapent votre nom ?"],
    ["Envoyez-moi un e-mail.", "Avec plaisir. À quelle adresse puis-je vous écrire, et à quel nom ?"],
    ["Nous ne sommes pas intéressés.", "Très bien, merci pour votre temps. Bonne journée."],
]

# clé: (libellé, ce que le logiciel fait ensuite)
CALL_RESULTS = {
    "no_answer": ("Pas de réponse", "Nouvel appel dans 2 jours ouvrés"),
    "voicemail": ("Répondeur", "Nouvel appel dans 3 jours ouvrés"),
    "email_requested": ("E-mail demandé", "Un e-mail est préparé tout de suite"),
    "interested": ("Intéressé", "Relance dans 2 jours ouvrés, séquence arrêtée"),
    "meeting": ("Rendez-vous obtenu", "Le rendez-vous est noté, séquence arrêtée"),
    "quote": ("Devis demandé", "Une opportunité est créée"),
    "future_need": ("Besoin futur", "Rappel à la date choisie"),
    "has_provider": ("Prestataire en place", "Réactivation dans 90 jours"),
    "wrong_person": ("Mauvais interlocuteur", "Tâche : trouver le bon contact"),
    "bad_contact": ("Coordonnées incorrectes", "Tâche : corriger les coordonnées"),
    "not_interested": ("Non intéressé", "Séquence arrêtée"),
    "opposition": ("Opposition", "Plus aucune sollicitation, définitivement"),
}

STAGES = {"besoin": "Besoin identifié", "rdv": "Rendez-vous", "devis": "Devis envoyé",
          "nego": "Négociation", "signe": "Signé", "perdu": "Perdu"}
# rôle: (libellé, jours avant l'événement où commencer la prospection, catégorie de prospect)
EVENT_ROLES = {"organisateur": ("Organisateur", 270, "organisateur"), "lieu": ("Lieu", 240, "lieu"),
               "agence": ("Agence événementielle", 210, "agence_evenementielle"), "sponsor": ("Sponsor", 120, "sponsor"),
               "exposant": ("Exposant", 90, "exposant")}
PARTNER_MODELS = {"apporteur": "Apporteur d'affaires", "revendeur": "Revendeur", "marque_blanche": "Marque blanche"}
COSTS = {"sous_traitance": "Sous-traitance", "design": "Design et images", "hebergement": "Hébergement et domaine",
         "licences": "Licences et outils", "contenus": "Textes et traductions", "autres": "Autres coûts"}
SERVICES = ["Site vitrine", "Refonte de site", "Boutique en ligne", "Site d'événement ou de congrès", "Application web", "Référencement (SEO)", "Maintenance"]
DATE_KINDS = {"lancement": "Réunion de lancement", "contenus": "Réception des contenus", "maquette": "Présentation de la maquette",
              "validation": "Validation du client", "mise_en_ligne": "Mise en ligne", "formation": "Formation du client", "autre": "Autre échéance"}
PRIORITIES = {"haute": "Urgente", "normale": "Normale", "basse": "Peut attendre"}
TODO_STATUSES = {"a_faire": "À faire", "en_cours": "En cours", "termine": "Terminée"}
TODO_CATEGORIES = {"commercial": "Commercial", "design": "Design", "developpement": "Développement", "maintenance": "Maintenance",
                   "administration": "Administration", "finance": "Finance", "studio": "Développement du studio"}

# Une phrase par jour, à côté du titre « Aujourd'hui ».
SPLASHES = [
    'Un appel de plus !',
    "Aujourd'hui, on signe !",
    'Le oui est au bout du fil !',
    'Ose, puis relance !',
    'Petit pas, gros client !',
    'Décroche, souris, propose !',
    'Zéro excuse, un premier appel !',
    'Ton futur client attend !',
    'Fais-le maintenant !',
    'La régularité gagne !',
    "Un non te rapproche d'un oui !",
    'Ton café, ton clavier, ton client !',
    'Vise le congrès !',
    'Le premier appel lance tout !',
    'Commence, le reste suivra !',
    'Personne ne le fera pour toi !',
    "Plus fort qu'hier !",
    "Relancer, c'est gagner !",
    'Ta journée, tes règles !',
    'Un email peut tout changer !',
    'Reste simple, reste direct !',
    'Avance, même lentement !',
    'Le talent, ça se montre !',
    'Allez, on y va !',
    'Fini vaut mieux que parfait !',
    'Chaque appel compte !',
    "Fais du bruit aujourd'hui !",
    'Tu construis ton studio !',
    "La chance aime l'action !",
    'Encore un, puis un café !',
    'Pense grand, commence petit !',
    'Le trac passe, le contrat reste !',
    'On se souvient de qui rappelle !',
    'Demain se prépare ce matin !',
    'Une heure à fond !',
    'Garde le cap !',
    'Tu sais faire, montre-le !',
    'Les clients aiment les décidés !',
    'Rien ne résiste au travail !',
    'Fais simple, fais bien !',
    'Un contact, une chance !',
    'Maquette, code, signature !',
    'On ne lâche rien !',
    "Le plus dur, c'est commencer !",
    "Ton énergie s'entend !",
    "Ouvre une porte aujourd'hui !",
    'Tu es à un appel près !',
    'Droit au but !',
    'Le terrain récompense !',
    "Transforme l'essai !",
    'Discipline avant motivation !',
    'Fais connaître ton nom !',
    'Sois bref, sois bon !',
    'Une relance, un contrat !',
    'Prends ta place !',
    "Le silence n'est pas un non !",
    'Bouge, le monde suivra !',
    "Ton travail mérite d'être vu !",
    'Cinq appels, zéro regret !',
    'Ça se joue maintenant !',
    'Écoute, puis propose !',
    'Reviens plus fort !',
    'Fais la différence !',
    'Chaque jour, une brique !',
    'Tu vas cartonner !',
    'Crois en ton prix !',
    'Le bon client existe !',
    "Passe à l'action !",
    'Écoute, code, signe !',
    'Lève la tête, fonce !',
    "Aujourd'hui compte !",
    'Un pas de plus que les autres !',
    'Fais-les dire oui !',
    'La peur ment souvent !',
    'Garde le sourire au téléphone !',
    'Travaille, puis savoure !',
    'Sois impossible à oublier !',
    'Tout commence par bonjour !',
    'Tiens bon, ça paie !',
    'Va chercher ton année !',
    'Le meilleur plan est en route !',
    'Propose, ils disposeront !',
    'Joue pour gagner !',
    'Une page, un client, une histoire !',
    "Plus d'action, moins de doute !",
    'Montre ce que tu vaux !',
    'Ne négocie pas avec la flemme !',
    'Les grands ont commencé petits !',
    'Ton nom va circuler !',
    'Encore une mise en ligne !',
    'Attaque par le plus dur !',
    'Fais-en une habitude !',
    'Le prochain est le bon !',
    'Rends ta journée utile !',
    'Tu avances, continue !',
    'Le succès aime les têtus !',
    "Sème aujourd'hui !",
    'À fond, sans pression !',
    'Prêt ? Appelle !',
    "C'est ton moment !",
]

DEFAULTS = {
    "signature": "Elias Koch\nEK Development\nek-dev.com",
    "website": "https://ek-dev.com",
    # [nouveaux emails, appels] par jour. L'échauffement de la boîte limite les envois tout seul.
    "quotas": {"sante": [6, 1], "congres": [6, 2], "entreprises": [6, 2], "vins": [2, 0], "partenaires": [0, 0]},
    "sequence": [[0, "email", "initial"], [3, "call", ""], [7, "email", "relance_1"],
                 [14, "call", ""], [21, "email", "relance_2"], [90, "reactivation", ""]],
    # Des valeurs de départ, à régler par Elias dans Réglages.
    "provider_day_cost": 350, "margin_target": 60, "margin_alert": 40, "commission_pct": 10,
    "hourly_rate": 40, "quote_follow_days": 5,
    "monthly_target": 3000, "annual_target": 36000,
    # Les étapes d'un projet (dbvision/work.py). Elles se renomment et s'ajoutent dans Réglages.
    "project_statuses": [["confirme", "Confirmé"], ["cadrage", "Cadrage"], ["maquette", "Maquette"], ["developpement", "Développement"],
                         ["validation", "Validation client"], ["livre", "En ligne"], ["cloture", "Clôturé"], ["annule", "Annulé"]],
    # Tâches qui reviennent. Semaine : 0 = lundi. Mois : jour du mois.
    "routines": [{"key": "paiements", "title": "Vérifier les paiements attendus", "rhythm": "semaine", "day": 0, "category": "finance", "on": 1},
                 {"key": "bilan", "title": "Lire le bilan de la semaine", "rhythm": "semaine", "day": 4, "category": "studio", "on": 1},
                 {"key": "maintenance", "title": "Mettre à jour et vérifier les sites en maintenance", "rhythm": "mois", "day": 1, "category": "maintenance", "on": 1},
                 {"key": "sauvegardes", "title": "Vérifier la date de la dernière sauvegarde", "rhythm": "mois", "day": 1, "category": "administration", "on": 1},
                 {"key": "objectifs", "title": "Faire le point sur les objectifs du mois", "rhythm": "mois", "day": 1, "category": "studio", "on": 1}],
    # La demande d'avis après une mise en ligne (dbvision/reviews.py). Ajoute le lien de ta page d'avis dans Textes.
    "review_on": 1, "review_days": 3,
    "review_tu": "Merci encore pour ta confiance, j'espère que ton nouveau site te plaît 🙌\n\nSi tu as 2 petites minutes, un avis sur ton expérience avec moi m'aiderait beaucoup à faire connaître EK Development.\n\nMerci encore et à très vite !\n\nElias",
    "review_vous": "Merci encore pour votre confiance ! J'espère que votre nouveau site vous plaît 😊\n\nSi vous avez 2 petites minutes, un avis sur votre expérience m'aiderait beaucoup à faire connaître EK Development.\n\nMerci encore, et au plaisir de travailler à nouveau ensemble !\n\nElias",
    # La recherche automatique de la nuit (dbvision/auto.py). L'Alsace d'abord, puis toute la France.
    "auto_on": 0, "auto_searches": 5, "auto_reserve_days": 5,
    "auto_zones": "Strasbourg et Bas-Rhin, Colmar et Mulhouse, Nancy et Metz, Paris et Île-de-France, Lyon et Grenoble, Dijon et Reims, Lille, Bordeaux, Toulouse, Nantes et Rennes, Marseille et Montpellier, Nice et Cannes",
}

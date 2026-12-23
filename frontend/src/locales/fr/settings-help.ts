// Help text of each setting on the Settings page, by key. English is en/settings-help.ts,
// else the comment above it in .env.example; keep these in step when one changes. A missing key shows the English text.
export const settingsHelp: Record<string, string> = {
  TELEPHONY_PROVIDER: "D'où viennent les enregistrements et à quoi se connecte le softphone.",
  GOVOICE_COOKIE:
    "Rempli automatiquement quand vous vous connectez à GoVoice depuis l'application (Paramètres > Se connecter à GoVoice). Ou collez-le à la main : DevTools > Réseau > la requête « Enregistrement » > l'en-tête « Cookie ».",
  GOVOICE_RECORDINGS_DIR:
    "Dossier qui sert les fichiers mp3. Laissez vide pour le détecter automatiquement depuis la page Enregistrement.",
  GOVOICE_VERIFY_SSL: "À désactiver uniquement si le serveur utilise un certificat auto-signé.",
  SOFTPHONE_WS_URL: "Le WebSocket WebRTC de GoVoice.",
  SOFTPHONE_DOMAIN: "Domaine SIP sur lequel les postes s'enregistrent.",
  SOFTPHONE_USER_PREFIX:
    "Placé devant le poste pour former l'identifiant SIP : le poste 100 se connecte en 1759512535_100. Vide : déduit de GOVOICE_RECORDINGS_DIR (govoice_enreg_1759512535).",
  SOFTPHONE_ICE_SERVERS:
    "Serveurs STUN/TURN pour l'audio des appels, séparés par des virgules. TURN avec identifiant : turn:user:password@host:3478",
  SECRET_KEY:
    "Clé qui chiffre les mots de passe enregistrés dans la base (identifiants du softphone). N'importe quel long texte aléatoire. Vide : une clé aléatoire est créée une fois dans data/secret.key (sauvegardez-la avec la base). La changer rend les mots de passe enregistrés illisibles.",
  RECORDING_CLOCK_OFFSET_MINUTES:
    "Les appels du poste sont associés à leurs enregistrements GoVoice par l'heure. Si l'horloge de GoVoice avance sur celle de ce serveur (par ex. serveur en UTC et GoVoice à l'heure tunisienne), la différence en minutes (par ex. 60 ; négative si elle retarde).",
  DESK_IDLE_PROMPT_MINUTES:
    "Un agent en prise d'appels qui reste au poste autant de minutes sans appeler personne est invité à appeler (à nouveau toutes les mêmes minutes tant que cela dure). Chaque relance est journalisée pour les admins (Opérations > KPI > Relances d'inactivité). 0 : désactivé.",
  DESK_EARNED_BREAK:
    "Proposer une pause à un agent quand il a clôturé assez d'appels. Le compte repart après chaque pause prise. Elle est enregistrée comme « Pause méritée », visible sur le tableau et les KPI.",
  ALERT_IDLE_MINUTES:
    "Un agent qui prend des appels mais n'est pas en ligne : aucun appel, un contact servi mais pas appelé, ou un appel encore en cours de clôture.",
  ALERT_LONG_CALL_MINUTES: "Un appel toujours en cours après cette durée.",
  ALERT_NO_ANSWER_STREAK: "Pour le même agent, aujourd'hui.",
  ALERT_CONTACT_RATE_WINDOW_MINUTES: "Les dernières minutes d'appels, comparées aux 7 jours précédents.",
  ALERT_CONTACT_RATE_DROP_PERCENT:
    "De combien le taux de contact doit baisser par rapport aux 7 derniers jours de chaque campagne. 40 : par ex. 30 % de contacts joints au lieu de 50 %.",
  ALERT_CONTACT_RATE_MIN_CALLS:
    "Appels clôturés sur cette période pour que le taux compte. Il en faut trois fois plus sur les 7 jours précédents.",
  ALERT_CALLBACK_OVERDUE_MINUTES: "Un rappel toujours en attente après son échéance.",
  ALERT_MISSED_CALL_MINUTES: "Un appel entrant manqué que personne n'a rappelé.",
  CRM_PROVIDER:
    "D'où le poste d'appel prend ses leads et où il écrit les résultats d'appel. Automatique : le CRM intégré, ou Twenty si une clé API est renseignée ci-dessous.",
  CRM_QUEUE_BATCH:
    "Combien de contacts le poste d'appel charge du CRM à la fois. La file en contient au plus autant et charge le lot suivant une fois ceux-ci traités ; baissez-le si le CRM n'arrive pas à répondre pour des listes plus longues. 0 : pas de limite.",
  CRM_BASE_URL:
    "Les appels sont associés aux contacts du CRM ayant le même numéro (Appels > un appel > onglet CRM).",
  CRM_API_KEY:
    "Dans Twenty : Settings > APIs & Webhooks > créer une clé API. Laissez vide pour désactiver l'onglet CRM.",
  CRM_VERIFY_SSL: "À désactiver uniquement si le CRM utilise un certificat auto-signé.",
  WHATSAPP_SEND_VIA:
    "Par où passent les messages WhatsApp du poste d'appel. chatwoot : la boîte WhatsApp de votre Chatwoot, pour que chaque message et la réponse du client soient dans la même conversation Chatwoot. whatsapp : directement par l'API WhatsApp Cloud de Meta. Les actions rapides ci-dessous restent les mêmes quand vous changez, tant que les deux utilisent le même compte WhatsApp Business.",
  CHATWOOT_BASE_URL:
    "L'adresse de votre Chatwoot, par ex. https://chat.example.com",
  CHATWOOT_API_TOKEN:
    "Dans Chatwoot : votre photo (en bas à gauche) > Paramètres du profil > Jeton d'accès. Les messages apparaissent comme envoyés par cet utilisateur, qui doit être administrateur ou agent de la boîte.",
  CHATWOOT_ACCOUNT_ID:
    "Le numéro dans l'adresse de Chatwoot après /accounts/, par ex. 1 dans https://chat.example.com/app/accounts/1/dashboard",
  CHATWOOT_INBOX_ID:
    "La boîte WhatsApp depuis laquelle envoyer. Vide : la boîte WhatsApp du compte, s'il n'en a qu'une.",
  WHATSAPP_TOKEN:
    "Depuis le tableau de bord d'applications Meta > WhatsApp > API Setup. Utilisez le jeton permanent d'un utilisateur système (Business Settings > System users) avec whatsapp_business_messaging et whatsapp_business_management : le jeton temporaire affiché sur API Setup expire après un jour.",
  WHATSAPP_PHONE_NUMBER_ID:
    "L'« ID du numéro de téléphone » depuis lequel les messages sont envoyés (pas le numéro lui-même).",
  WHATSAPP_BUSINESS_ACCOUNT_ID:
    "L'« ID du compte WhatsApp Business », où se trouvent les modèles de messages approuvés : affiché sous le numéro sur la page WhatsApp > API Setup de l'application. Pas le « Business ID » du portefeuille (business.facebook.com > Business info), même si l'application retrouve le bon compte à partir de celui-ci si le jeton y a accès.",
  WHATSAPP_API_VERSION: "Version de l'API Graph.",
  TRANSCRIBE_PROVIDER:
    "Whisper est gratuit et tourne sur vos propres machines. ElevenLabs et OpenAI sont des services payants.",
  WHISPER_MODEL:
    "Les modèles plus précis demandent plus de mémoire. Les modèles tunisien et arabe sont téléchargés et convertis à la première utilisation (nécessite requirements-convert.txt).",
  WHISPER_MODEL_DIR: "Où les modèles sont stockés. Vide = data/models dans ce projet.",
  WHISPER_DEVICE: "Automatique utilise le GPU s'il y en a un.",
  WHISPER_LANGUAGE:
    "Vide = détection automatique par appel. Mettez « ar » si la plupart des appels sont en derja, « fr » s'ils sont surtout en français.",
  WHISPER_PROMPT:
    "Phrase d'exemple dans le style de vos appels (derja en écriture arabe, mots français en écriture latine, noms de produits). Fortement recommandé : améliore nettement la transcription derja/français.",
  ANALYSIS_BACKEND:
    "Avec les deux, Cursor prend le relais quand Claude n'est pas disponible ou que sa limite de session est atteinte.",
  CLAUDE_BACKEND:
    "L'abonnement utilise la CLI Claude Code connectée à votre offre Pro ou Max. Une clé API est facturée à l'usage.",
  CLAUDE_CODE_OAUTH_TOKEN:
    "Uniquement pour un serveur ou Docker : lancez `claude setup-token` sur votre PC et collez le jeton ici.",
  CURSOR_MODEL: "Modèle pour l'analyse Cursor. composer-2.5 est la valeur par défaut actuelle.",
  FEEDBACK_LANGUAGE: "Langue dans laquelle les retours sont rédigés",
  VOICE_ANALYSIS:
    "Écouter l'enregistrement lui-même, pas seulement la transcription, pour noter le ton de voix de l'agent. Le modèle d'émotions est converti une fois sur ce serveur (nécessite requirements-voice.txt, ou INSTALL_VOICE=true avec Docker). Sans lui, seuls le volume et la hauteur sont mesurés.",
  VOICE_MODEL: "Converti une seule fois : à la première étape vocale, ou avec Installer maintenant.",
  TRANSCRIBE_RUNS_ON:
    "Avec les agents distants uniquement, les appels attendent dans une file jusqu'à ce qu'un agent soit en ligne.",
  VOICE_RUNS_ON: "Un agent télécharge le modèle d'émotions converti depuis ce serveur.",
  ANALYZE_RUNS_ON:
    "Peut différer de la transcription : par ex. transcrire sur un PC avec GPU et analyser sur ce serveur.",
  AGENT_DOWNLOAD_URL:
    "Où télécharger l'installateur de l'agent Windows, affiché lors de l'ajout d'un agent (facultatif). Ou copiez l'installateur dans le dossier downloads/ du répertoire de données et il est proposé depuis ce serveur.",
  AUTO_PROCESS:
    "true = tant que l'interface web tourne, récupérer régulièrement les nouveaux appels depuis GoVoice et les télécharger, transcrire et analyser automatiquement (sans rapports de coaching). Effet immédiat, sans redémarrage.",
  AUTO_PROCESS_MINUTES: "Minutes entre deux exécutions automatiques.",
  SKIP_NUMBERS:
    "Les appels vers ou depuis ces numéros ne sont jamais téléchargés, transcrits ni analysés, par ex. les téléphones de nos propres agents appelés via la VoIP. Séparez-les par des virgules. Avec ou sans +216 ; un poste (101) ignore tous ses appels.",
  SHARE_ON_LAN:
    "Les collègues du même réseau peuvent se connecter, et ouvrir les liens de partage sans se connecter. Windows peut demander d'autoriser Python dans le pare-feu.",
  PUBLIC_URL:
    "L'adresse de l'application quand elle est hébergée, par ex. https://calls.example.com. Utilisée dans les liens de partage et par les applications d'IA qui se connectent (elles exigent HTTPS).",
  COOKIE_SECURE:
    "À activer quand l'application est servie en HTTPS. En HTTP simple, personne ne peut rester connecté.",
  SESSION_DAYS: "Ensuite, il faut se reconnecter.",
  ADMIN_USERNAME:
    "Créé au démarrage de l'application s'il n'existe pas encore. Ajoutez les autres sur la page Utilisateurs.",
  META_CAPI_ENABLED:
    "true = envoyer à Meta l'étape du CRM atteinte par chaque lead Facebook (En discussion, Compte créé, Actif, Rejeté…), pour qu'il apprenne quelles publicités à formulaire amènent des marchands qui s'inscrivent et en trouve d'autres. Toutes les quelques minutes, chaque étape une seule fois. Les leads sans identifiant de lead Meta ne sont jamais envoyés. Prend effet sans redémarrage.",
  META_CAPI_DATASET_ID:
    "Le jeu de données (pixel) qui reçoit les événements : Gestionnaire d'événements > Sources de données > l'ID du jeu de données. Configurez-le pour les leads (Paramètres > Prospects de conversion / CRM) pour que Meta utilise les étapes pour vos publicités à formulaire.",
  META_CAPI_TOKEN:
    "Jeton d'accès de l'API Conversions : Gestionnaire d'événements > le jeu de données > Paramètres > API Conversions > Générer un jeton d'accès.",
  META_CAPI_GOAL_STAGE:
    "L'étape qui fait un bon lead. Choisissez la même que l'étape à optimiser dans le Gestionnaire d'événements. Un lead qui la dépasse directement (par exemple vers une étape plus loin) reçoit aussi cet événement, pour que Meta le compte quand même.",
  META_CAPI_LOST_STAGES: "Les étapes qui signifient que le lead est perdu, séparées par des virgules : jamais comptées comme au-delà de l'objectif.",
  META_CAPI_LEAD_ID_FIELD:
    "Le champ de contact qui contient l'identifiant de lead Meta (« l:1234567890123456 » ou juste les chiffres), rempli quand le lead arrive du formulaire Facebook.",
  META_CAPI_TEST_EVENT_CODE:
    "Gestionnaire d'événements > le jeu de données > Tester les événements affiche un code (ex. TEST12345). Tant qu'il est renseigné, les événements s'y affichent et ne comptent pas : remplissez-le pour vérifier, videz-le pour passer en réel.",
  META_CAPI_SYNC_MINUTES: "Minutes entre deux envois.",
  META_CAPI_API_VERSION: "Version de l'API Graph.",
  POSTGRES_PASSWORD:
    "Le mot de passe du PostgreSQL lancé par docker compose : lettres et chiffres. Inutilisé si DATABASE_URL est défini.",
  DB_POOL_SIZE: "Nombre maximum de connexions que l'application garde ouvertes vers PostgreSQL.",
};

import type { mcp as en } from "../en/mcp";
import type { Translation } from "../types";

export const mcp: Translation<typeof en> = {
  "mcp.title": "Accès IA (MCP)",
  "mcp.description":
    "Permettez à des applications d'IA (Claude, ChatGPT, Cursor, VS Code, n8n…) de lire les appels, transcriptions, analyses, notes, retours et rapports, pour les analyser dans votre propre session d'IA. Lecture seule : elles ne peuvent rien modifier ni appeler personne.",
  "mcp.address": "Adresse MCP",
  "mcp.oauthOn": "Connexion activée",
  "mcp.oauthOff": "Jetons uniquement",
  "mcp.oauthOffHint":
    "Les applications qui se connectent seules (claude.ai, ChatGPT, connecteurs de Claude Desktop) ont besoin de l'application en HTTPS : renseignez PUBLIC_URL dans Partage et hébergement. Les jetons d'API fonctionnent partout.",
  "mcp.howTo": "Comment connecter",
  "mcp.howTo.connector":
    "claude.ai, Claude Desktop, ChatGPT et les autres applications avec des connecteurs : ajoutez un connecteur personnalisé avec l'adresse MCP. L'application ouvre une page ici où un administrateur l'autorise.",
  "mcp.howTo.local": "Une application sur ce PC peut aussi lancer le serveur elle-même, sans jeton :",
  "mcp.tokens": "Jetons d'API",
  "mcp.noTokens": "Aucun jeton d'API pour l'instant.",
  "mcp.tokenLabel": "À quoi il sert",
  "mcp.tokenLabelPlaceholder": "ex. Cursor sur mon portable",
  "mcp.createToken": "Créer un jeton",
  "mcp.revoke": "Révoquer",
  "mcp.revoked": "Jeton révoqué",
  "mcp.tokenCreated": "Nouveau jeton d'API",
  "mcp.tokenCreatedHint":
    "Copiez-le maintenant : il ne sera plus affiché. Quiconque l'a peut lire les données des appels : gardez-le comme un mot de passe.",
  "mcp.copy": "Copier",
  "mcp.copied": "Copié",
  "mcp.couldntCopy": "Copie impossible : sélectionnez le texte et copiez-le à la main",
  "mcp.apps": "Applications connectées",
  "mcp.noApps": "Aucune application ne s'est encore connectée.",
  "mcp.signOut": "Déconnecter",
  "mcp.signedOut": "Application déconnectée",
  "mcp.as": "en tant que {user}",
  "mcp.created": "créé le {date}",
  "mcp.since": "depuis le {date}",
  "mcp.lastUsed": "utilisé le {date}",
  "mcp.neverUsed": "jamais utilisé",
  "mcp.on": "Activé",
  "mcp.off": "Désactivé",
  "mcp.enable": "Autoriser les applications d'IA",
  "mcp.offHint":
    "Désactivé : aucune application d'IA ne peut lire les données des appels, toute demande est refusée. Vos jetons et applications connectées sont conservés pour quand vous le réactiverez.",
  "mcp.turnedOn": "Accès IA activé",
  "mcp.turnedOff": "Accès IA désactivé",
  "mcp.getToken": "Obtenir un jeton",
  "mcp.getTokenHint":
    "Nommez le jeton d'après l'application ou le PC qui l'utilisera, pour savoir lequel révoquer plus tard.",
  "mcp.stillOff":
    "L'accès IA est encore désactivé : activez-le avec l'interrupteur pour que le jeton fonctionne.",
  "mcp.yourToken": "Votre jeton",
  "mcp.setup.claudeCode": "Claude Code : à lancer dans un terminal",
  "mcp.setup.json":
    "Cursor, VS Code, Claude Desktop et les autres applications avec un fichier de configuration mcpServers",
  "mcp.setup.other": "Toute autre application (n8n…) : l'adresse, et cet en-tête",
  "mcp.howTo.token":
    "Pour Claude Code, Cursor, n8n et les autres applications qui prennent un jeton. Vous obtenez la configuration à coller, jeton compris.",
};

// Paramètres > Sauvegarde (components/backup-panel.tsx).
import type { backup as en } from "../en/backup";
import type { Translation } from "../types";

export const backup: Translation<typeof en> = {
  "backup.title": "Sauvegarde",
  "backup.description":
    "Téléchargez tout dans un seul fichier ZIP : chaque appel avec sa transcription, son analyse, ses notes, son résultat et le ton de la voix, les évaluations données, les contacts, les appels du poste d'appel et les rapports de coaching. Des feuilles Excel à lire, et toutes les données en JSON. Les mots de passe et jetons d'accès ne sont jamais inclus.",
  "backup.includeAudio": "Inclure les enregistrements",
  "backup.audioSize": "Environ {size} de plus",
  "backup.period": "Appels de la période",
  "backup.periodHint": "Seuls les appels et l'activité du poste d'appel de cette période. Les contacts, les campagnes et les rapports de coaching sont toujours inclus en entier.",
  "backup.create": "Créer une sauvegarde",
  "backup.running": "Sauvegarde en cours… Cela peut prendre quelques minutes ; vous pouvez quitter cette page.",
  "backup.ready": "Sauvegarde prête à télécharger",
  "backup.failed": "La sauvegarde a échoué",
  "backup.couldntDelete": "Impossible de supprimer la sauvegarde",
  "backup.withAudio": "Avec enregistrements",
  "backup.calls_one": "{count} appel",
  "backup.calls_other": "{count} appels",
  "backup.download": "Télécharger",
  "backup.deleteTitle": "Supprimer cette sauvegarde ?",
  "backup.deleteHint": "La sauvegarde du {date} est supprimée du serveur. Les copies téléchargées sont conservées.",
};

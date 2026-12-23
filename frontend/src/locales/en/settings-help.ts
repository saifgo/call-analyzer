// English help for the settings whose comment in .env.example is written for people editing the file ("true = ...",
// lists of values the page shows as a menu). The others show that comment.
export const settingsHelp: Record<string, string> = {
  POSTGRES_PASSWORD:
    "The password of the PostgreSQL that docker compose starts: letters and digits. Not used when DATABASE_URL is set.",
  DB_POOL_SIZE: "Connections the app keeps open to PostgreSQL, at most.",
  GOVOICE_VERIFY_SSL: "Turn off only if the server uses a self-signed certificate.",
  CRM_VERIFY_SSL: "Turn off only if the CRM uses a self-signed certificate.",
  SOFTPHONE_WS_URL: "GoVoice's WebRTC WebSocket.",
  DESK_EARNED_BREAK:
    "Offer an agent a break once they've closed enough calls. The count starts again after each break they take. It's logged as an \"Earned break\" pause, shown on the board and the KPIs.",
  ALERT_IDLE_MINUTES:
    "An agent taking calls who isn't on one: no call, a contact served but not dialed, or a call still being closed.",
  ALERT_LONG_CALL_MINUTES: "A call still going after this long.",
  ALERT_NO_ANSWER_STREAK: "For the same agent, today.",
  ALERT_CALLBACK_OVERDUE_MINUTES: "A callback still waiting this long after it came due.",
  ALERT_MISSED_CALL_MINUTES: "A missed incoming call nobody has called back.",
  ALERT_CONTACT_RATE_DROP_PERCENT:
    "How much lower than each campaign's last 7 days the contact rate must be. 40: e.g. 30% of contacts reached instead of 50%.",
  ALERT_CONTACT_RATE_WINDOW_MINUTES: "The latest minutes of calls, compared with the 7 days before.",
  ALERT_CONTACT_RATE_MIN_CALLS:
    "Calls closed over that period for the contact rate to count. The 7 days before need three times as many.",
  CRM_PROVIDER:
    "Where the call desk takes its leads and writes call results. Automatic: the built-in CRM, or Twenty if it has an API key below.",
  TELEPHONY_PROVIDER: "Where recordings come from and what the softphone signs in to.",
  WHATSAPP_TOKEN:
    "From Meta's App Dashboard > WhatsApp > API Setup. Use a System User's permanent token (Business Settings > System users) with whatsapp_business_messaging and whatsapp_business_management: the temporary one shown on API Setup expires after a day.",
  TRANSCRIBE_PROVIDER:
    "Whisper is free and runs on your own machines. ElevenLabs and OpenAI are paid services.",
  WHISPER_MODEL:
    "More accurate models need more memory. The Tunisian and Arabic ones are downloaded and converted on first use (needs requirements-convert.txt).",
  WHISPER_DEVICE: "Automatic uses the GPU when there is one.",
  ANALYSIS_BACKEND:
    "With both, Cursor takes over when Claude isn't available or its session limit is reached.",
  CLAUDE_BACKEND:
    "The subscription uses the Claude Code CLI signed in to your Pro or Max plan. An API key is paid per use.",
  CLAUDE_CODE_OAUTH_TOKEN:
    "Only for a server or Docker: run `claude setup-token` on your PC and paste the token here.",
  VOICE_ANALYSIS:
    "Listen to the recording itself, not just the transcript, to score the agent's tone of voice. The emotion model is converted once on this server (needs requirements-voice.txt, or INSTALL_VOICE=true with Docker). Without it, only loudness and pitch are measured.",
  VOICE_MODEL: "Converted once: at the first voice step, or with Install now.",
  TRANSCRIBE_RUNS_ON: "With remote agents only, calls wait in a queue until one is online.",
  VOICE_RUNS_ON: "An agent downloads the converted emotion model from this server.",
  ANALYZE_RUNS_ON:
    "Can differ from transcription: e.g. transcribe on a PC with a GPU and analyze on this server.",
  SHARE_ON_LAN:
    "Colleagues on the same network can sign in, and open share links without signing in. Windows may ask to allow Python through the firewall.",
  PUBLIC_URL:
    "Where people reach the app when it's hosted, e.g. https://calls.example.com. Used in share links, and by AI apps that sign in (those need HTTPS).",
  COOKIE_SECURE: "Turn on when the app is served over HTTPS. Over plain HTTP, nobody can stay signed in.",
  SESSION_DAYS: "After that, people sign in again.",
  ADMIN_USERNAME: "Created when the app starts, if it doesn't exist yet. Add everyone else on the Users page.",
};

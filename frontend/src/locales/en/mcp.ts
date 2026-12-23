// Settings → AI access: AI apps reading the call data over MCP (see call_analyzer/mcp_server.py).
export const mcp = {
  "mcp.title": "AI access (MCP)",
  "mcp.description":
    "Let AI apps (Claude, ChatGPT, Cursor, VS Code, n8n…) read the calls, transcripts, analyses, scores, feedback and reports, to analyze them in your own AI session. Read-only: they can't change anything or call anyone.",
  "mcp.address": "MCP address",
  "mcp.oauthOn": "Sign-in on",
  "mcp.oauthOff": "Tokens only",
  "mcp.oauthOffHint":
    "Apps that sign in by themselves (claude.ai, ChatGPT, Claude Desktop connectors) need the app on HTTPS: set PUBLIC_URL under Sharing & hosting. API tokens work everywhere.",
  "mcp.howTo": "How to connect",
  "mcp.howTo.connector":
    "claude.ai, Claude Desktop, ChatGPT and other apps with connectors: add a custom connector with the MCP address. The app opens a page here where an admin allows it.",
  "mcp.howTo.local": "An app on this PC can also start the server itself, without a token:",
  "mcp.tokens": "API tokens",
  "mcp.noTokens": "No API tokens yet.",
  "mcp.tokenLabel": "What it's for",
  "mcp.tokenLabelPlaceholder": "e.g. Cursor on my laptop",
  "mcp.createToken": "Create token",
  "mcp.revoke": "Revoke",
  "mcp.revoked": "Token revoked",
  "mcp.tokenCreated": "New API token",
  "mcp.tokenCreatedHint":
    "Copy it now: it won't be shown again. Anyone who has it can read the call data, so keep it like a password.",
  "mcp.copy": "Copy",
  "mcp.copied": "Copied",
  "mcp.couldntCopy": "Couldn't copy: select the text and copy it by hand",
  "mcp.apps": "Signed-in apps",
  "mcp.noApps": "No app has signed in yet.",
  "mcp.signOut": "Sign out",
  "mcp.signedOut": "App signed out",
  "mcp.as": "as {user}",
  "mcp.created": "created {date}",
  "mcp.since": "since {date}",
  "mcp.lastUsed": "last used {date}",
  "mcp.neverUsed": "never used",
  "mcp.on": "On",
  "mcp.off": "Off",
  "mcp.enable": "Allow AI apps",
  "mcp.offHint":
    "Off: no AI app can read the call data, and every request is refused. Your tokens and signed-in apps are kept for when you turn it back on.",
  "mcp.turnedOn": "AI access turned on",
  "mcp.turnedOff": "AI access turned off",
  "mcp.getToken": "Get a token",
  "mcp.getTokenHint":
    "Name the token after the app or the PC that will use it, so you know which one to revoke later.",
  "mcp.stillOff": "AI access is still off: turn it on with the switch for the token to work.",
  "mcp.yourToken": "Your token",
  "mcp.setup.claudeCode": "Claude Code: run in a terminal",
  "mcp.setup.json":
    "Cursor, VS Code, Claude Desktop and other apps with an mcpServers config file",
  "mcp.setup.other": "Any other app (n8n…): the address, and this header",
  "mcp.howTo.token":
    "For Claude Code, Cursor, n8n and other apps that take a token. You get the settings to paste, with the token filled in.",
};

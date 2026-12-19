# Connecting Luna to your work tools

Luna's briefing ("brief me", "what needs my attention") and its work tools read from these.
Each one is optional; the briefing says which are missing and why.

All keys go in the server's `/srv/luna/.env`. After editing it, apply with:

```bash
cd /srv/luna && docker compose up -d     # recreates the container with the new .env
```

Sign-ins that open a browser page (Google, Microsoft) must reach Luna on `127.0.0.1:8899`,
because that is the redirect address registered with Google and Microsoft. From the PC, open
a tunnel first and leave it running while you sign in:

```bash
ssh -N -L 8899:127.0.0.1:8899 user@my-server
```

The tokens those sign-ins return are saved in `data/runtime_secrets.json` on the data volume,
so they survive restarts and rebuilds and take priority over old values in `.env`.

## Google (Gmail, Calendar, Drive, Tasks): reconnect

The saved sign-in was revoked or expired. `google_workspace_client_id` and
`google_workspace_client_secret` are already set, so only the sign-in is needed:

1. Open the tunnel above.
2. On the PC, open http://127.0.0.1:8899/api/integrations/workspace/google/oauth/start and
   approve every permission.
3. You'll see "Google Workspace connected!".

If it expires again after about a week: the Google Cloud project's OAuth consent screen is in
**Testing**, where Google expires refresh tokens after 7 days. In Google Cloud Console, open
APIs & Services › OAuth consent screen (Audience) and choose **Publish app**. For your own
account the "unverified app" warning is expected; click Advanced › Continue.

## GitHub: new token

The current token belongs to a suspended account, so every GitHub call returns 403. Either get
the account reinstated (github.com/contact) or use a token from another account:

1. github.com › Settings › Developer settings › Personal access tokens › **Tokens (classic)** ›
   Generate new token.
2. Scopes: `repo` and `read:org`. Pick an expiry you'll remember to renew.
3. In `.env`: `github_token=ghp_…`. Optional: `github_default_repo=owner/repo`.

A classic token is used because the briefing's searches (`review-requested:@me`,
`assignee:@me`) cover every repository you can see, including ones in organizations.

## Slack

1. https://api.slack.com/apps › Create New App › From scratch; choose your workspace.
2. OAuth & Permissions:
   - **User Token Scopes**: `search:read` (required for "messages to me" in the briefing).
   - **Bot Token Scopes**: `channels:history`, `groups:history`, `chat:write`, `users:read`.
3. Install to Workspace, then copy both tokens into `.env`:
   - `slack_user_token=xoxp-…` (Slack only lets user tokens search)
   - `slack_bot_token=xoxb-…` (reading channels, posting)
4. Optional, for chatting with Luna in Slack: Basic Information › Signing Secret →
   `slack_signing_secret=…`, and set Event Subscriptions to
   `https://my-server.my-tailnet.ts.net:8899/api/channels/slack`.

## Jira (Atlassian Cloud)

1. https://id.atlassian.com/manage-profile/security/api-tokens › Create API token.
2. In `.env`:
   - `jira_base_url=https://<your-site>.atlassian.net`
   - `jira_email=<the email you sign in to Atlassian with>`
   - `jira_api_token=<the token>`

Luna sees exactly what that account sees. The briefing lists open issues assigned to you,
highest priority first.

## Microsoft 365 (Outlook, Calendar, OneDrive, To Do, Teams)

1. https://entra.microsoft.com › App registrations › New registration.
   - Supported account types: *Accounts in any organizational directory and personal Microsoft
     accounts*.
   - Redirect URI: platform **Web**,
     `http://127.0.0.1:8899/api/integrations/workspace/microsoft/oauth/callback`.
2. Certificates & secrets › New client secret. Copy its **Value** (shown once).
3. In `.env`:
   - `microsoft_workspace_client_id=<Application (client) ID from Overview>`
   - `microsoft_workspace_client_secret=<the secret value>`
   - `microsoft_workspace_tenant_id=common` (or your organization's tenant ID to allow only it)
4. `docker compose up -d`, open the tunnel, then open
   http://127.0.0.1:8899/api/integrations/workspace/microsoft/oauth/start and sign in.

Luna asks for: User.Read, Mail.ReadWrite, Mail.Send, Calendars.ReadWrite, Files.ReadWrite,
Tasks.ReadWrite, Team.ReadBasic.All, Channel.ReadBasic.All, offline_access. None needs an
administrator, but a work organization can still block user consent; then an admin must approve
the app once. If a personal Microsoft account refuses the Teams permissions, set
`microsoft_workspace_tenant_id=consumers` and sign in again.

## Taiga (self-hosted tracker)

See [taiga.md](taiga.md). Keys: `taiga_base_url`, `taiga_username`, `taiga_password`,
`taiga_project`.

## Checking

Ask Luna "brief me". The last lines list each source as ✓ or say why it isn't included.

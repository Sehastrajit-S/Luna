# Luna integrations

Open **Settings → Integrations** to browse Luna's built-in plugin catalog. GitHub connects with a personal access token. Spotify and Gmail use browser sign-in on the computer running Luna. If the server needs its own Google OAuth client, enter its ID and secret under **Integrations** before signing in.

New installs start with **Allow reads**. Choose **Allow reads and writes** for actions such as creating GitHub pull requests, controlling Spotify playback, or sending Gmail messages. Existing connections retain their previous access. Provider permissions and Luna chat confirmations still apply.

**Disable access** stops Luna from using the Spotify or Gmail connection, including for background jobs. Gmail shares its Google sign-in with other Google Workspace features, which retain access. GitHub's **Disconnect** clears its managed token. Uninstall resets the plugin's permissions and removes access.

## Contribute a plugin

Use the [plugin guide](../server/plugins/README.md) and the [provider template](../server/plugins/_template/). The [GitHub lifecycle tests](../tests/tools/test_plugin_manager.py) verify the flow with a simulated provider account.

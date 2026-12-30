# Built-in plugins

[GitHub](github/) shows how to define an integration, verify a user's credential, and implement the provider's [API client](github/client.py). [The manager](manager.py) stores connection state and enforces read and write permissions. [The catalog](catalog.py) explicitly lists providers shipped with Luna.

1. Copy [_template](_template/) into a folder named for your provider. Set a unique plugin ID and provide the real credential setup URL and scope instructions.
2. Implement `verify` to check the supplied credential with the provider and return the account name. Add the provider to the catalog once verification and the client are implemented.
3. Call `credential_for(plugin_id)` in the API client before authenticated reads. Pass `write=True` for operations that change remote state. Continue to use the app's user confirmations for those operations.
4. Test installation, rejected credentials, read-only permissions, and disconnect with a simulated provider account.

## Cards

A plugin can also set `card`: a function that returns a short live list. Luna serves it at `/api/plugins/<id>/card`, and the Displays app can then add it as a page on a Luna display, with nothing else to write. [ClearML](clearml/) is an example. Use `credential_fields` when connecting takes more than one value.

The [plugin route](../routers/plugins.py) exposes status and display metadata. The [settings UI](../../interfaces/desktop/src/renderer/plugins/) builds the integration cards from the catalog. [Spotify](spotify/) and [Gmail](gmail/) show how to use provider sign-in and enforce permissions with `require_oauth_access()` before provider calls. OAuth credentials stay in their provider stores. Luna keeps the permission and enabled connection state in the plugin registry.

The background scheduler registers [Spotify activity sync](../runtime/processes/spotify_activity/) and [delivery checks](../runtime/processes/delivery_watch/). They use the same plugin clients and permission checks as calls from Luna's UI and tools.

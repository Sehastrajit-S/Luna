"""Copy this folder to start a built-in integration adapter."""

from server.plugins.definition import Plugin, PluginError


async def verify(credential: str) -> str:
    """Return the account name after checking the credential with the provider."""
    raise PluginError("This example provider is not connected to an API yet.")


PLUGIN = Plugin(
    id="example-provider",
    name="Example Provider",
    description="Describe what this integration can read or change.",
    credential_label="API token",
    credential_url="https://example.com/account",
    credential_help="Describe the minimum permissions the token needs.",
    verify=verify,
    legacy_credential=lambda: "",
)

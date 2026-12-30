"""ClearML connection metadata and account verification."""

import json

from server.plugins.definition import Plugin, PluginError
from server.plugins.clearml.client import account_name, jobs_card


def parse(credential: str) -> dict:
    try:
        saved = json.loads(credential)
    except ValueError as exc:
        raise PluginError("Enter the ClearML address, access key and secret key.") from exc
    if not isinstance(saved, dict) or not all(isinstance(saved.get(k), str) and saved[k] for k in ("server", "access_key", "secret_key")):
        raise PluginError("Enter the ClearML address, access key and secret key.")
    if not saved["server"].startswith(("https://", "http://")):
        raise PluginError("The ClearML address must start with https:// or http://.")
    return saved


async def verify_clearml(credential: str) -> str:
    return await account_name(parse(credential))


async def card(credential: str) -> dict:
    return await jobs_card(parse(credential))


PLUGIN = Plugin(
    id="clearml",
    name="ClearML",
    description="See your training jobs and their progress, and get told when one finishes or fails.",
    credential_label="ClearML credentials",
    credential_url="https://app.clear.ml/settings/workspace-configuration",
    credential_help="In ClearML, open Settings, then Workspace, and create new credentials. Luna only reads jobs.",
    credential_fields=(
        {"id": "server", "label": "API address", "type": "url", "placeholder": "https://api.clear.ml"},
        {"id": "access_key", "label": "Access key", "type": "text", "placeholder": ""},
        {"id": "secret_key", "label": "Secret key", "type": "password", "placeholder": ""},
    ),
    verify=verify_clearml,
    card=card,
)

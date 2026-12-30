"""Explicit list of integration adapters shipped with Luna."""

from server.plugins.clearml import PLUGIN as CLEARML
from server.plugins.github import PLUGIN as GITHUB
from server.plugins.gmail import PLUGIN as GMAIL
from server.plugins.spotify import PLUGIN as SPOTIFY

PLUGINS = {plugin.id: plugin for plugin in (GITHUB, SPOTIFY, GMAIL, CLEARML)}

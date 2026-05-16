"""Shared Azure OpenAI chat client.

Every agent (orchestrator, file_master, and the sub-agents) needs the same
`OpenAIChatCompletionClient` built from the `AZURE_OPENAI_*` env vars. This one
function is the single place that construction lives — no copy-paste.

Requires the env vars to be loaded already (app.py calls load_dotenv first).
"""

from __future__ import annotations

from os import environ

from agent_framework.openai import OpenAIChatCompletionClient


def build_chat_client() -> OpenAIChatCompletionClient:
    return OpenAIChatCompletionClient(
        model=environ["AZURE_OPENAI_DEPLOYMENT_NAME"],
        api_key=environ["AZURE_OPENAI_API_KEY"],
        azure_endpoint=environ["AZURE_OPENAI_ENDPOINT"],
        api_version=environ["AZURE_OPENAI_API_VERSION"],
    )

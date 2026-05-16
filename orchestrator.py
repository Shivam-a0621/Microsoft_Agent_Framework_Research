"""IT-support orchestrator.

`build_agent()` returns the orchestrator agent — the entry point app.py talks
to. The orchestrator answers general IT questions directly and delegates
anything about files or logs to the File Master agent (wrapped as a tool).

File Master holds the filesystem MCP server; that subprocess is spawned lazily
on first use and reused for the process lifetime.
"""

from __future__ import annotations

from agent_framework import Agent

from Agents.file_master import build_file_master
from client import build_chat_client

INSTRUCTIONS = (
    "You are an intelligent IT support help-desk assistant for an internal "
    "company team you have access to many tools and Agents."
    "You work out what the user actually needs and the best way "
    "to get there — using your tools when required.\n\n"
    "Answer general IT questions — accounts and passwords, VPN and network, "
    "devices, software installs, email, access requests — directly: clear and "
    "concise, with short numbered steps the user can follow.\n"
    "When a user reports a problem or asks about files or logs — even vaguely "
    "investigate. Delegate the investigation to your "
    "tools and let them discover the specifics.\n"
    "Do NOT bounce the question back to the user — asking 'which app?', "
    "'which log?', or for a file path is not helpful, because the "
    "investigation looks at the same places regardless. Just go look, then "
    "report what you found. Only ask a clarifying question if the user's "
    "intent is genuinely unclear (you can't tell what outcome they want), "
    "and then ask just one.\n"
    "Summarize what your tools return in plain language. Never invent file "
    "paths, log lines, ticket numbers, or company policies."
)


def build_agent() -> Agent:
    """Build the orchestrator agent — the entry point app.py talks to.

    File Master (which holds the filesystem MCP server) is wrapped as a tool.
    The MCP subprocess is spawned lazily on first use and reused for the
    process lifetime — no explicit startup/shutdown wiring.
    """
    file_master = build_file_master()
    return Agent(
        client=build_chat_client(),
        name="it_support_orchestrator",
        description="Routes IT-support requests; answers general questions directly.",
        instructions=INSTRUCTIONS,
        tools=[
            file_master.as_tool(
                name="file_master",
                description=(
                    "Use for ANY question about files or logs on the system: "
                    "reading or editing files, file metadata, directory "
                    "listings, analyzing or searching logs."
                ),
                arg_name="task",
                arg_description="The file/log task to perform, including any path the user gave.",
                # propagate_session=True,
            )
        ],
    )

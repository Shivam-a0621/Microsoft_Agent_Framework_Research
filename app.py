"""Teams bot entrypoint.

The orchestrator agent answers IT-support questions in a Teams 1:1 chat and
delegates file/log work to the File Master agent. `on_message` loads the saved
AgentSession, streams the agent's reply chunk-by-chunk into Teams, then saves
the session back.

NOTE: HITL approval was attempted via `approval_mode` on `MCPStdioTool` +
`Agent.as_tool()`, but the resume doesn't route through nested agents
(empirically verified — OpenAI 400). The previous HITL plumbing is
commented out at the bottom for reference; the replacement uses a
Workflow-based design (see plan file).

Run:  python app.py        (listens on localhost:3978)
"""

from __future__ import annotations

import sys
import traceback

# import uuid                                                # HITL only
from os import environ
from pathlib import Path

from aiohttp.web import Application, Request, Response, run_app
from dotenv import load_dotenv

# from agent_framework.observability import configure_otel_providers
# from agent_framework import Message                       # HITL only

from microsoft_agents.activity import load_configuration_from_env
from microsoft_agents.authentication.msal import MsalConnectionManager
from microsoft_agents.hosting.aiohttp import CloudAdapter, start_agent_process
from microsoft_agents.hosting.core import (
    AgentApplication,
    # CardFactory,                                          # HITL only
    MemoryStorage,
    # MessageFactory,                                       # HITL only
    TurnContext,
    TurnState,
)

# from cards import build_approval_card                    # HITL only
from orchestrator import build_agent
from state import ConvState

# Load .env by absolute path so it works regardless of the launch directory.
load_dotenv(Path(__file__).resolve().parent / ".env")
agent_config = load_configuration_from_env(environ)

# Print a full OpenTelemetry trace of every agent run, LLM call, and tool call
# to the terminal. enable_sensitive_data also includes prompt/response text —
# verbose, but useful while learning. Call once, at startup.
# configure_otel_providers(enable_console_exporters=True, enable_sensitive_data=True)

STORAGE = MemoryStorage()
CONNECTION_MANAGER = MsalConnectionManager(**agent_config)
ADAPTER = CloudAdapter(connection_manager=CONNECTION_MANAGER)
AGENT_APP = AgentApplication[TurnState](
    storage=STORAGE, connection_manager=CONNECTION_MANAGER
)

# Built once — all per-conversation state lives in TurnState, not the agent.
# AGENT = build_agent()


from Agents.file_master import build_file_master

AGENT = build_file_master()


@AGENT_APP.conversation_update("membersAdded")
async def on_members_added(context: TurnContext, _state: TurnState):
    for m in context.activity.members_added:
        if m.id != context.activity.recipient.id:
            await context.send_activity(
                "Hi! I'm your IT support assistant. Ask me about accounts, "
                "VPN, network, devices, software, or access — I'll help where I can."
            )


@AGENT_APP.activity("message")
async def on_message(context: TurnContext, state: TurnState):
    text = (context.activity.text or "").strip()
    if not text:
        return

    print(f"[bot] turn: text={text!r}", file=sys.stderr)

    # Restore conversation memory from TurnState, or start a fresh session.
    conv = ConvState(state)
    session = conv.session or AGENT.create_session()

    # Stream the reply chunk-by-chunk. On Teams this shows live typing updates;
    # on non-streaming channels the helper just sends the final message.
    context.streaming_response.queue_informative_update("Wait Assistant is thinking...")
    try:
        async for chunk in AGENT.run(text, session=session, stream=True):
            if chunk.user_input_requests:
                for req in chunk.user_input_requests:
                    fc = req.function_call
                    fn = fc.name if fc else "?"
                    args = fc.arguments if fc else "?"
                    print(
                        f"[bot] HITL pause: id={req.id} fn={fn} args={args}",
                        file=sys.stderr,
                    )
            if chunk.text:
                context.streaming_response.queue_text_chunk(chunk.text)
    except Exception as e:
        print(f"[bot] agent error: {e}", file=sys.stderr)
        traceback.print_exc()
        context.streaming_response.queue_text_chunk(
            "Sorry — something went wrong while I was working on that. Please try again."
        )
    finally:
        # Persist conversation memory for the next turn and close the stream.
        conv.session = session
        await context.streaming_response.end_stream()
        print("[bot] turn done", file=sys.stderr)


@AGENT_APP.error
async def on_error(context: TurnContext, error: Exception):
    print(f"[on_turn_error] {error}", file=sys.stderr)
    traceback.print_exc()
    try:
        await context.send_activity("Something went wrong. Please try again.")
    except Exception:
        pass


async def messages(req: Request) -> Response:
    res = await start_agent_process(req, AGENT_APP, ADAPTER)
    return res or Response(status=200)


WEB_APP = Application()
WEB_APP.router.add_post("/api/messages", messages)


if __name__ == "__main__":
    PORT = int(environ.get("PORT", 3978))
    print(f"IT support bot running on port {PORT}")
    run_app(WEB_APP, host="localhost", port=3978)


# ── HITL plumbing (COMMENTED OUT — being replaced by a Workflow-based design) ──
#
# The approach below — pause via approval_mode in MCPStdioTool, surface
# user_input_requests, render an Adaptive Card, resume via
# to_function_approval_response — does NOT work when the approval-needing tool
# lives inside a sub-agent wrapped via Agent.as_tool(). The wrapper raises and
# exits; the inner run is finalized, not suspended; the resume can't route the
# approval response back. Empirically verified to fail with OpenAI 400.
# Preserved here only for reference.
#
# async def _run_and_stream(context, conv, session, stream) -> None:
#     """Stream an agent run; if it pauses for approval, stage and send card."""
#     context.streaming_response.queue_informative_update("Wait Suubu is thinking...")
#     pending_requests: list = []
#     try:
#         async for chunk in stream:
#             if chunk.text:
#                 context.streaming_response.queue_text_chunk(chunk.text)
#             if chunk.user_input_requests:
#                 pending_requests.extend(chunk.user_input_requests)
#     except Exception as e:
#         print(f"[on_message] agent error: {e}", file=sys.stderr)
#         traceback.print_exc()
#         context.streaming_response.queue_text_chunk(
#             "Sorry — something went wrong while I was working on that."
#         )
#     finally:
#         conv.session = session
#         await context.streaming_response.end_stream()
#
#     if pending_requests:
#         hitl_id = uuid.uuid4().hex
#         conv.pending_approval = {"id": hitl_id, "requests": pending_requests}
#         card = build_approval_card(pending_requests, hitl_id)
#         await context.send_activity(
#             MessageFactory.attachment(CardFactory.adaptive_card(card))
#         )
#
#
# async def _handle_approval_decision(context, conv, value, *, approved) -> None:
#     """Handle an Approve/Reject card click: resume the paused run."""
#     pending = conv.pending_approval
#     if not pending or pending.get("id") != value.get("hitl_id"):
#         await context.send_activity("That approval has expired — please ask me again.")
#         return
#     conv.pending_approval = None
#     session = conv.session
#     if session is None:
#         await context.send_activity("I lost the context for that approval.")
#         return
#     contents: list = [
#         req.to_function_approval_response(approved=approved)
#         for req in pending["requests"]
#     ]
#     note = (value.get("message") or "").strip()
#     if note:
#         contents.append(f"Note from the user along with the decision: {note}")
#     await _run_and_stream(
#         context, conv, session,
#         AGENT.run(Message("user", contents), session=session, stream=True),
#     )
#
# # And the on_message branches that dispatched card submits / guarded pending state:
# #
# # value = context.activity.value if isinstance(context.activity.value, dict) else None
# # action = (value or {}).get("action")
# # if action in ("hitl_approve", "hitl_reject"):
# #     await _handle_approval_decision(context, conv, value, approved=(action == "hitl_approve"))
# #     return
# # if conv.pending_approval:
# #     await context.send_activity(
# #         "I'm waiting on your decision — please use the Approve/Reject buttons above."
# #     )
# #     return

"""App state.

Thin wrappers over the SDK's `TurnState` so the rest of the app never touches
raw string keys. Two scopes, two classes:

- `ConvState`  — ConversationState scope: per Teams conversation.
- `UserState`  — UserState scope: per Teams user, shared across *all* their
                 conversations (lives above conversation).

Both are constructed per turn from the `TurnState` passed to a handler.
Later steps add more properties here (pending approvals, handoff bridge, ...).
"""

from __future__ import annotations

from agent_framework import AgentSession
from microsoft_agents.hosting.core import TurnState


class ConvState:
    """Typed accessors for ConversationState values (per conversation)."""

    def __init__(self, state: TurnState) -> None:
        self._state = state

    @property
    def session(self) -> AgentSession | None:
        """The agent's conversation memory (an AgentSession), or None if unset."""
        return self._state.get_value("ConversationState.session", lambda: None)

    @session.setter
    def session(self, value: AgentSession) -> None:
        self._state.set_value("ConversationState.session", value)

    @property
    def pending_approval(self) -> dict | None:
        """A staged HITL approval awaiting the user's Approve/Reject click.

        Shape: {"id": "<uuid>", "requests": [Content, ...]}. Set when a run
        pauses on a write tool; cleared when the user responds. Lives in
        MemoryStorage as live objects (fine in-process).
        """
        return self._state.get_value("ConversationState.pending_approval", lambda: None)

    @pending_approval.setter
    def pending_approval(self, value: dict | None) -> None:
        self._state.set_value("ConversationState.pending_approval", value)


class UserState:
    """Typed accessors for UserState values (per user, across all conversations).

    Holds user-specific info that should persist beyond a single conversation.
    Step 1 only defines identity fields; later steps add more as needed.
    """

    def __init__(self, state: TurnState) -> None:
        self._state = state

    @property
    def name(self) -> str | None:
        """The user's display name."""
        return self._state.get_value("UserState.name")

    @name.setter
    def name(self, value: str) -> None:
        self._state.set_value("UserState.name", value)

    @property
    def email(self) -> str | None:
        """The user's email address."""
        return self._state.get_value("UserState.email")

    @email.setter
    def email(self, value: str) -> None:
        self._state.set_value("UserState.email", value)

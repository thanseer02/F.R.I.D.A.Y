"""Follow-up query rewriter using the last few conversation turns."""

from __future__ import annotations

from collections.abc import Sequence

from assistant.interfaces.llm import ChatMessage, LLMBackend


async def rewrite_query(
    user_message: str,
    recent_history: Sequence[ChatMessage],
    backend: LLMBackend,
) -> str:
    """Rewrite a follow-up message into a standalone search query using up to 4 turns."""
    cleaned = user_message.strip()
    if not recent_history:
        return cleaned

    context_turns = recent_history[-4:]
    transcript = "\n".join(f"{msg.role}: {msg.content}" for msg in context_turns)

    prompt = [
        ChatMessage(
            role="system",
            content=(
                "Rewrite the user's latest message into a concise, standalone web search "
                "query using the conversation context. Output ONLY the search query, "
                "with no quotes or explanation."
            ),
        ),
        ChatMessage(
            role="user",
            content=f"Conversation:\n{transcript}\n\nLatest message: {cleaned}",
        ),
    ]

    try:
        chunks: list[str] = []
        async for chunk in backend.chat(
            prompt,
            stream=False,
            temperature=0.0,
            num_predict=32,
        ):
            chunks.append(chunk)
        rewritten = "".join(chunks).strip().strip('"').strip("'")
        return rewritten if rewritten else cleaned
    except Exception:
        return cleaned

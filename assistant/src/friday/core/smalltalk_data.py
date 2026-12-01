"""Static greeting and small-talk response variants (zero network/LLM usage)."""

from __future__ import annotations

TIME_GREETINGS: dict[str, list[tuple[str, str]]] = {
    "morning": [
        ("morning_1", "Good morning{comma_name}! How can I help you today?"),
        ("morning_2", "Morning{comma_name}! Ready when you are."),
        ("morning_3", "Good morning{comma_name}! What's on the agenda?"),
        ("morning_4", "Rise and shine{comma_name}! How can I help this morning?"),
        ("morning_5", "Fresh morning{comma_name} — what are we working on?"),
    ],
    "afternoon": [
        ("afternoon_1", "Good afternoon{comma_name}! How can I help?"),
        ("afternoon_2", "Afternoon{comma_name}! What would you like to tackle?"),
        ("afternoon_3", "Hey{comma_name}, good afternoon! Need a hand with anything?"),
        ("afternoon_4", "Good afternoon{comma_name}! Ready whenever you are."),
        ("afternoon_5", "Hope your day's going smoothly{comma_name} — how can I help?"),
    ],
    "evening": [
        ("evening_1", "Good evening{comma_name}! How can I help tonight?"),
        ("evening_2", "Evening{comma_name}! Wrapping something up or exploring?"),
        ("evening_3", "Good evening{comma_name}! What's on your mind?"),
        ("evening_4", "Hey{comma_name}, good evening! Ready to help."),
        ("evening_5", "Nice evening{comma_name} — what can I look into for you?"),
    ],
    "night": [
        ("night_1", "Hey{comma_name}, burning the midnight oil? How can I help?"),
        ("night_2", "Quiet night{comma_name}. What can I help you with?"),
        ("night_3", "Good late night{comma_name} — keep it easy, what do you need?"),
        ("night_4", "Still up{comma_name}? I'm here whenever you need a hand."),
        ("night_5", "Late session{comma_name}? Let me know how I can help."),
    ],
}

FIRST_RUN_GREETING = (
    "first_run_1",
    "Hi{comma_name}, I'm {persona_name}, your local assistant. "
    "I can chat and search the web. What would you like to do?",
)

RETURNING_GREETINGS: list[tuple[str, str]] = [
    ("returning_1", "Welcome back{comma_name}! Good to see you again. How can I help?"),
    ("returning_2", "Welcome back{comma_name}! Ready whenever you are."),
    ("returning_3", "Long time no see{comma_name} — welcome back! What's first?"),
]

SAME_DAY_GREETINGS: list[tuple[str, str]] = [
    ("same_day_1", "Back again{comma_name}! What's next?"),
    ("same_day_2", "Hey again{comma_name}! What are we doing next?"),
    ("same_day_3", "Right back at it{comma_name} — how can I help?"),
]

GOODBYE_VARIANTS: dict[str, list[str]] = {
    "morning": ["See you soon{comma_name}! Have a great morning."],
    "afternoon": ["See you soon{comma_name}! Have a productive afternoon."],
    "evening": ["See you soon{comma_name}! Enjoy your evening."],
    "night": ["See you soon{comma_name}. Get some rest!"],
}

SMALLTALK_REPLIES: dict[str, list[str]] = {
    "hi": [
        "Hey{comma_name}! How can I help?",
        "Hi{comma_name}! Good to see you — what's up?",
        "Hello{comma_name}! Ready when you are.",
    ],
    "morning": [
        "Good morning{comma_name}! How's your day starting?",
        "Morning{comma_name}! What can I help you with today?",
    ],
    "afternoon": [
        "Good afternoon{comma_name}! How can I help?",
        "Afternoon{comma_name}! What are we working on?",
    ],
    "evening": [
        "Good evening{comma_name}! What can I help with?",
        "Evening{comma_name}! How's it going?",
    ],
    "night": [
        "Good night{comma_name} — sleep well when you wrap up!",
        "Night{comma_name}! Let me know if you need one last thing.",
    ],
    "how_are_you": [
        "Doing great and running lean{comma_name}! How are you doing?",
        "All systems nominal{comma_name}! How can I help?",
        "Doing well{comma_name}, thanks for asking! What's on your mind?",
    ],
    "whats_up": [
        "Not much{comma_name} — just idling quietly until you need me. What's up?",
        "Ready to help{comma_name}! Ask me anything or search the web.",
    ],
    "who_are_you": [
        "I'm {persona_name}, your lightweight local AI assistant powered by Ollama.",
    ],
    "what_can_you_do": [
        "I'm {persona_name}! Here's what I can do:\n"
        "- Chat locally with your Ollama model\n"
        "- Search the web with source citations\n"
        "- Commands: `friday desktop`, `friday chat`, `friday stats` (or `/stats` in chat)",
    ],
    "thanks": [
        "You're welcome{comma_name}!",
        "Happy to help{comma_name}!",
        "Anytime{comma_name}!",
    ],
    "ack": [
        "Got it{comma_name}! Let me know whenever you need something.",
        "Sounds good{comma_name}!",
    ],
    "bye": [
        "See you soon{comma_name}!",
        "Bye{comma_name}! Take care.",
    ],
    "help": [
        "Ask any question in plain text, or include time-sensitive words (like 'latest' or 'weather') for web search. "
        "CLI commands: `friday desktop`, `friday chat`, `friday stats`.",
    ],
}

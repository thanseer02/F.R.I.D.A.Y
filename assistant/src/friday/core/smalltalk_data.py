"""Static greeting, small-talk, and error templates with {name} addressing placeholders."""

from __future__ import annotations

TIME_GREETINGS: dict[str, list[tuple[str, str]]] = {
    "morning": [
        ("morning_1", "Good morning, {name}! How can I help you today?"),
        ("morning_2", "{name}, morning! Ready when you are."),
        ("morning_3", "Good morning, {name}! What's on the agenda?"),
        ("morning_4", "Rise and shine, {name}! How can I help this morning?"),
        ("morning_5", "Fresh morning, {name} — what are we working on?"),
    ],
    "afternoon": [
        ("afternoon_1", "Good afternoon, {name}! How can I help?"),
        ("afternoon_2", "{name}, afternoon! What would you like to tackle?"),
        ("afternoon_3", "Hey {name}, good afternoon! Need a hand with anything?"),
        ("afternoon_4", "Good afternoon, {name}! Ready whenever you are."),
        ("afternoon_5", "Hope your day's going smoothly, {name} — how can I help?"),
    ],
    "evening": [
        ("evening_1", "Good evening, {name}! How can I help tonight?"),
        ("evening_2", "{name}, evening! Wrapping something up or exploring?"),
        ("evening_3", "Good evening, {name}! What's on your mind?"),
        ("evening_4", "Hey {name}, good evening! Ready to help."),
        ("evening_5", "Nice evening, {name} — what can I look into for you?"),
    ],
    "night": [
        ("night_1", "Hey {name}, burning the midnight oil? How can I help?"),
        ("night_2", "Quiet night, {name}. What can I help you with?"),
        ("night_3", "Good late night, {name} — keep it easy, what do you need?"),
        ("night_4", "Still up, {name}? I'm here whenever you need a hand."),
        ("night_5", "Late session, {name}? Let me know how I can help."),
    ],
}

FIRST_RUN_GREETING = (
    "first_run_1",
    "Hi {name}, I'm {persona_name}, your local assistant. "
    "I can chat and search the web. What would you like to do?",
)

RETURNING_GREETINGS: list[tuple[str, str]] = [
    ("returning_1", "Welcome back, {name}! Good to see you again. How can I help?"),
    ("returning_2", "Welcome back, {name}! Ready whenever you are."),
    ("returning_3", "Long time no see, {name} — welcome back! What's first?"),
]

SAME_DAY_GREETINGS: list[tuple[str, str]] = [
    ("same_day_1", "Back again, {name}! What's next?"),
    ("same_day_2", "Hey again, {name}! What are we doing next?"),
    ("same_day_3", "Right back at it, {name} — how can I help?"),
]

GOODBYE_VARIANTS: dict[str, list[str]] = {
    "morning": [
        "See you soon, {name}! Have a great morning.",
        "Take care, {name} — have a productive morning!",
    ],
    "afternoon": [
        "See you soon, {name}! Have a productive afternoon.",
        "Catch you later, {name}!",
    ],
    "evening": [
        "See you soon, {name}! Enjoy your evening.",
        "Have a relaxing evening, {name}!",
    ],
    "night": [
        "See you soon, {name}. Get some rest!",
        "Goodnight, {name} — rest well!",
    ],
}

SMALLTALK_REPLIES: dict[str, list[str]] = {
    "hi": [
        "Hey, {name}! How can I help?",
        "{name}, hi! Good to see you — what's up?",
        "Hello, {name}! Ready when you are.",
        "Hey there! What can I do for you?",
    ],
    "morning": [
        "Good morning, {name}! How's your day starting?",
        "{name}, good morning! What can I help you with today?",
    ],
    "afternoon": [
        "Good afternoon, {name}! How can I help?",
        "Afternoon, {name}! What are we working on?",
    ],
    "evening": [
        "Good evening, {name}! What can I help with?",
        "Evening, {name}! How's it going?",
    ],
    "night": [
        "Good night, {name} — sleep well when you wrap up!",
        "Night, {name}! Let me know if you need one last thing.",
    ],
    "how_are_you": [
        "I'm doing great, {name}. How about you?",
        "Doing great and running lean, {name}! How are you doing?",
        "All systems nominal, {name}! How can I help?",
        "Running smoothly and ready whenever you need me.",
    ],
    "whats_up": [
        "Not much, {name} — just idling quietly until you need me. What's up?",
        "Ready to help, {name}! Ask me anything or search the web.",
        "All quiet here — what would you like to explore?",
    ],
    "who_are_you": [
        "I'm {persona_name}, your lightweight local AI assistant powered by Ollama, {name}.",
        "I'm {persona_name}, your lightweight local AI assistant powered by Ollama.",
    ],
    "what_can_you_do": [
        "I'm {persona_name}! Here's what I can do:\n"
        "- Chat locally with your Ollama model\n"
        "- Search the web with source citations\n"
        "- Commands: `friday desktop`, `friday chat`, `friday stats` (or `/stats` in chat)",
    ],
    "thanks": [
        "You're welcome, {name}!",
        "Happy to help, {name}!",
        "Anytime, {name}!",
        "Of course — happy to help!",
    ],
    "ack": [
        "Got it, {name}! Let me know whenever you need something.",
        "Sounds good, {name}!",
        "Right on it whenever you're ready.",
    ],
    "bye": [
        "See you soon, {name}!",
        "Bye, {name}! Take care.",
        "Take care — catch you next time!",
    ],
    "help": [
        "Ask any question in plain text, or include time-sensitive words (like 'latest' or 'weather') for web search. "
        "CLI commands: `friday desktop`, `friday chat`, `friday stats`.",
    ],
}

ERROR_TEMPLATES: dict[str, list[str]] = {
    "ollama_offline": [
        "Sorry {name}, Ollama isn't running.",
        "Ollama appears offline right now, {name} — start it with `ollama serve`.",
        "Ollama isn't reachable right now.",
    ],
    "generic": [
        "Sorry {name}, {message}",
        "{message}",
    ],
}

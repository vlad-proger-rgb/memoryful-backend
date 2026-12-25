# Retry window for a week whose days have not all been analyzed yet.
WEEK_DIGEST_RETRY_COUNTDOWN = 30 * 60
WEEK_DIGEST_MAX_RETRIES = 4

# Catalog prices are USD per this many tokens.
TOKENS_PER_PRICE_UNIT = 1_000_000

CHAT_TITLE_MAX_LEN = 60

CHAT_MESSAGE_MAX_CHARS = 100_000
CHAT_MESSAGE_CONTEXT_SHARE = 0.1
CHARS_PER_TOKEN = 4

CHAT_MAX_MODEL_CALLS = 50
CHAT_SILENCE_TIMEOUT_SECONDS = 120

CHAT_STOPPED_EARLY = "The assistant stopped early. Please try again."
CHAT_STOPPED_BY_STEPS = (
    "This took too many steps, so the assistant stopped. Try asking for something narrower."
)
CHAT_STOPPED_BY_BUDGET = "This month's AI budget ran out, so the assistant stopped."
CHAT_STOPPED_BY_SILENCE = (
    "The AI model took too long to respond. Please try again, or pick a different model."
)
CHAT_STOPPED_EARLY_NOTE = "\n\n[This reply stopped early because of an error.]"

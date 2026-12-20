# Retry window for a week whose days have not all been analyzed yet.
WEEK_DIGEST_RETRY_COUNTDOWN = 30 * 60
WEEK_DIGEST_MAX_RETRIES = 4

# Catalog prices are USD per this many tokens.
TOKENS_PER_PRICE_UNIT = 1_000_000

CHAT_TITLE_MAX_LEN = 60
CHAT_STOPPED_EARLY = "The assistant stopped early. Please try again."
CHAT_STOPPED_EARLY_NOTE = "\n\n[This reply stopped early because of an error.]"

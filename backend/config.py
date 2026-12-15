from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env.local", extra="ignore")

    APP_NAME: str = "tuna-starlink-app"

    # Local art gallery (Beelink bind-mount or ./art in dev)
    ART_STORAGE_PATH: str = "./art"

    # xAI — short chat calls + Imagine for images
    XAI_API_KEY: str = ""
    XAI_BASE_URL: str = "https://api.x.ai/v1"
    # Stream slug / cheap text. Art director uses XAI_ART_MODEL (better briefs).
    XAI_CHAT_MODEL: str = "grok-4-1-fast-non-reasoning"
    # Art director — Grok 4.5 writes the Imagine SHOT paragraph (tokens << image $).
    XAI_ART_MODEL: str = "grok-4.5"
    # Imagine: quality ~$0.05/img @1K. Standard grok-imagine-image ~$0.02. Skip 2K for now.
    XAI_IMAGE_MODEL: str = "grok-imagine-image-quality"
    # Keep series posts landscape (16:9). Portrait shows as a thin middle bar.
    XAI_IMAGE_SIZE: str = "1792x1024"
    XAI_IMAGE_ASPECT_RATIO: str = "16:9"
    # Imagine resolution: "1k" (default, quality ~$0.05) or "2k" (quality ~$0.07).
    XAI_IMAGE_RESOLUTION: str = "1k"

    # Dry run: fake events + placeholder PNG, zero API spend
    DRY_RUN: bool = False

    # Scheduler: one plate at minute 0 of every second hour, America/New_York.
    # OFF by default — no unattended fires until SCHEDULE_ENABLED=true.
    # The job uses plate_trigger (every 2 hours). It does not read SCHEDULE_CRON,
    # the peak window, the interval, or the daily cap. Those fields stay so an
    # old env still loads.
    SCHEDULE_CRON: str = "0 */2 * * *"
    SCHEDULE_TIMEZONE: str = "America/New_York"
    SCHEDULE_INTERVAL_MINUTES: int = 120
    SCHEDULE_PEAK_START_HOUR: int = 0
    SCHEDULE_PEAK_END_HOUR: int = 24
    SCHEDULE_MAX_RUNS_PER_DAY: int = 24
    SCHEDULE_ENABLED: bool = False

    # After a successful generate (manual), post to X automatically when true.
    AUTO_PUBLISH: bool = False

    # Default art style key from prompts/styles.yaml (Planet Hack series)
    DEFAULT_STYLE: str = "data-tunnel"

    # News intake:
    #   rss|stream — lean RSS wire (default; free)
    #   xai        — ask Grok (often no live news → refuse; costs tokens)
    #   hybrid     — stream first, Grok if empty
    #   x|x-search — force X recent-search only when X_SEARCH_ENABLED
    EVENTS_SOURCE: str = "stream"

    # Re-fetch RSS at most this often. Short TTL so manual generates see new wire.
    # (Few posts/day — 20m is cheap; still skips back-to-back double-fetches.)
    RSS_INGEST_TTL_MINUTES: int = 20

    # X Recent Search is PAID. When enabled, prefer official brand posts
    # (SpaceX / Tesla / NVIDIA / xAI / OpenAI …) over Google News rewrites.
    # Publish/post still works with search OFF (RSS only).
    X_SEARCH_ENABLED: bool = False
    # One official-account query per lane then stop (cheaper + higher trust).
    X_SEARCH_PRIMARY_ONLY: bool = True
    X_SEARCH_TTL_MINUTES: int = 120
    X_SEARCH_MAX_RESULTS: int = 10

    # Optional local Lemonade on Beelink (text only — not image gen)
    EDGE_TEXT: str = "xai"  # xai | lemonade
    LEMONADE_URL: str = "http://127.0.0.1:13305"
    LEMONADE_MODEL: str = "Qwen3-4B-GGUF"

    # X OAuth 1.0a — the posting account's access tokens (post + media only by default)
    X_API_KEY: str = ""
    X_API_SECRET: str = ""
    X_ACCESS_TOKEN: str = ""
    X_ACCESS_TOKEN_SECRET: str = ""
    X_ACCOUNT_HANDLE: str = ""  # the posting account, e.g. @handle: set it in .env.local


settings = Settings()

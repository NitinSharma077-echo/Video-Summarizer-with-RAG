import os


def provider_key(name: str) -> str:
    """Local mode uses on-device models and the local Chroma store."""
    if os.getenv("STUDIO_LOCAL_ONLY") == "1":
        return ""
    value = os.getenv(name, "").strip()
    return "" if value == "YOUR_API_KEY" else value

"""Language codes (ISO 639-1, as Silo stores them) and their English names.

Silo gives each title's original language as a code. Radarr and Sonarr give a
name, so names are turned back into codes here when Silo has none.
"""
from __future__ import annotations

NAMES = {
    "en": "English", "fr": "French", "de": "German", "es": "Spanish", "it": "Italian", "pt": "Portuguese",
    "nl": "Dutch", "sv": "Swedish", "no": "Norwegian", "nb": "Norwegian Bokmål", "da": "Danish", "fi": "Finnish",
    "is": "Icelandic", "pl": "Polish", "cs": "Czech", "sk": "Slovak", "hu": "Hungarian", "ro": "Romanian",
    "bg": "Bulgarian", "el": "Greek", "tr": "Turkish", "ru": "Russian", "uk": "Ukrainian", "sr": "Serbian",
    "hr": "Croatian", "sl": "Slovenian", "et": "Estonian", "lv": "Latvian", "lt": "Lithuanian", "ga": "Irish",
    "cy": "Welsh", "ca": "Catalan", "eu": "Basque", "gl": "Galician", "he": "Hebrew", "ar": "Arabic",
    "fa": "Persian", "ur": "Urdu", "hi": "Hindi", "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "ml": "Malayalam",
    "kn": "Kannada", "mr": "Marathi", "pa": "Punjabi", "th": "Thai", "vi": "Vietnamese", "id": "Indonesian",
    "ms": "Malay", "tl": "Tagalog", "fil": "Filipino", "zh": "Chinese", "cn": "Cantonese", "ja": "Japanese",
    "ko": "Korean", "af": "Afrikaans", "sw": "Swahili", "zu": "Zulu", "xx": "No language",
}
_BY_NAME = {v.lower(): k for k, v in NAMES.items()}
_BY_NAME.update({"mandarin": "zh", "flemish": "nl", "portuguese (brazil)": "pt", "norwegian bokmal": "nb"})


def code(value) -> str | None:
    """A code from a code or a name ('en', 'English', {'name': 'English'}); None when unknown."""
    if isinstance(value, dict):
        value = value.get("name") or value.get("code")
    v = str(value or "").strip()
    if not v or v.lower() in ("any", "unknown", "original"):
        return None
    if v.lower() in NAMES:
        return v.lower()
    return _BY_NAME.get(v.lower())


def name(c: str) -> str:
    return NAMES.get(c, c)

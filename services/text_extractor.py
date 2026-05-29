import re

# Common words that look like place names but aren't
_BLOCKLIST = {
    "januar", "februar", "märz", "april", "mai", "juni", "juli", "august",
    "september", "oktober", "november", "dezember",
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
    "montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "nord", "süd", "ost", "west", "north", "south", "east", "west",
    "europa", "europe", "deutschland", "germany", "frankreich", "france",
    "the", "this", "that", "these", "those", "new", "old",
    "biber", "gans", "beaver", "goose", "castor", "branta",
}

# Patterns: preposition followed by a capitalized word (or two)
_PATTERNS = [
    # German: "in Bayern", "bei München", "am Rhein", "nahe Frankfurt"
    r'\b(?:in|bei|nahe|aus|nach|von|am|an der|im|entlang der?)\s+([A-ZÜÖÄ][a-züöäß]{2,}(?:[\s-][A-ZÜÖÄ][a-züöäß]{2,})?)',
    # English: "in Bavaria", "near Munich", "at the Rhine"
    r'\b(?:in|near|at|from|along|around)\s+(?:the\s+)?([A-Z][a-z]{2,}(?:[\s-][A-Z][a-z]{2,})?)',
    # French: "en Bavière", "près de Paris", "à Lyon"
    r'\b(?:en|dans|près de|à|au)\s+([A-ZÀ-Ö][a-zà-ö]{2,}(?:[\s-][A-ZÀ-Ö][a-zà-ö]{2,})?)',
    # Dutch: "in Utrecht", "bij Amsterdam", "nabij Rotterdam"
    r'\b(?:in|bij|te|nabij|langs)\s+([A-Z][a-z]{2,}(?:[\s-][A-Z][a-z]{2,})?)',
]

_COMPILED = [re.compile(p, re.UNICODE) for p in _PATTERNS]


def extract_location_hints(text: str | None) -> list[str]:
    """Return a deduplicated list of candidate place names found in text."""
    if not text:
        return []
    candidates: list[str] = []
    for pattern in _COMPILED:
        for match in pattern.finditer(text):
            name = match.group(1).strip().rstrip(".,;:!?")
            if name.lower() not in _BLOCKLIST and len(name) >= 3:
                candidates.append(name)
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for c in candidates:
        key = c.lower()
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return unique[:5]  # cap at 5 candidates per article

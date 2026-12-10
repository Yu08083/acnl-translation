import re
import unicodedata


ASCII_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "＇": "'"})
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
KANA = str.maketrans({code: code - 96 for code in [*range(0x30A1, 0x30F7), 0x30FD, 0x30FE]})
MAX_INPUT = 4096


def valid_unicode(value):
    return not any(0xD800 <= ord(char) <= 0xDFFF for char in value)


def normalize(text, language):
    text = unicodedata.normalize("NFKC", text).translate(ASCII_APOSTROPHES).translate(ASCII_LOWER)
    if language == "ja":
        text = text.translate(KANA)
    text = " ".join(text.split())
    if any(unicodedata.category(char)[0] in "LN" for char in text):
        text = text.rstrip("?!。、,.…！？，．")
    if len(text) >= 2 and not text.strip("w"):
        return "ww" if len(text) < 5 else "wwwww"
    return text


def bucket(text):
    hash_value = 2166136261
    for byte in text.encode("utf-8"):
        hash_value = ((hash_value ^ byte) * 16777619) & 0xFFFFFFFF
    return f"{hash_value & 255:02x}"


def language_pair(direction):
    match = re.fullmatch(r"([a-z]{2,3}(?:_[a-z0-9]+)?)-([a-z]{2,3}(?:_[a-z0-9]+)?)", direction)
    if match is None or match[1] == match[2]:
        raise ValueError(f"Invalid direction: {direction}")
    return match.groups()

import re
import struct
import zlib
from pathlib import Path
from functools import lru_cache

from normalize import normalize


MAGIC = b"ACNLTRDB"
FORMAT_VERSION = 1
HEADER = struct.Struct("<8sHH13I32s")
INDEX = struct.Struct("<III")
RECORD = struct.Struct("<IIIiIIIIIII")
TEMPLATE = struct.Struct("<9I")
RELATION = struct.Struct("<II")
UInt32 = struct.Struct("<I")
MODES = ("standard", "casual", "compact", "gaming", "formal")
MAX_TEXT_BYTES = 4096
MAX_RECORDS_PER_KEY = 4096
OFFENSIVE = 1 << 31
CONTEXT_REQUIRED = 1 << 30
ALIAS = 1 << 29
SAFE_SEGMENT = 1 << 28
SLOTS = tuple("item resident npc player town quantity money time date place color action state name number anime character manga light_novel work person game food song artist film species team brand animal quantity_plural".split())
SLOT_INDEX = {label: index for index, label in enumerate(SLOTS)}
WORK_SLOTS = sum(1 << SLOT_INDEX[label] for label in ("anime", "manga", "light_novel", "work", "game", "song", "film"))
VARIABLE = re.compile(r"\{([a-z][a-z0-9_]*)\}")


class StringTable:
    def __init__(self):
        self.data = bytearray(b"\x00\x00")
        self.offsets = {"": 0}

    def add(self, value):
        if value not in self.offsets:
            encoded = value.encode("utf-8", errors="strict")
            if b"\x00" in encoded or len(encoded) > MAX_TEXT_BYTES:
                raise ValueError(f"invalid binary string length or NUL: {value[:60]!r}")
            self.offsets[value] = len(self.data)
            self.data += struct.pack("<H", len(encoded))
            self.data += encoded
        return self.offsets[value]


def encode_flags(flags):
    return (OFFENSIVE if "offensive" in flags else 0) | (CONTEXT_REQUIRED if "context-required" in flags else 0)


@lru_cache(maxsize=256)
def category_slots(category):
    labels = set(re.split(r"[._/-]", category)) & SLOT_INDEX.keys()
    if "villagers" in category or "residents" in category:
        labels.add("resident")
    if "npcs" in category:
        labels.add("npc")
    if any(label in category.split(".") for label in ("items", "furniture", "clothing", "tools", "fish", "bugs", "fruit", "flowers", "fossils")):
        labels.add("item")
    if "light_novel" in category:
        labels.add("light_novel")
    return frozenset(labels)


def generate_binary(path, rows, version, *, source_language="ja", templates=()):
    strings = StringTable()
    dictionary_version = str(version) if isinstance(version, (str, int)) else ".".join(map(str, version))
    parts = dictionary_version.split(".")
    if len(parts) != 3 or any(not part.isascii() or not part.isdecimal() or len(part) > 9 for part in parts):
        raise ValueError("binary dictionary version must be a numeric triplet")
    version_offset = strings.add(dictionary_version)
    language_offset = strings.add(source_language)
    index, records, categories, relations = bytearray(), bytearray(), bytearray(), bytearray()
    category_ids = {}
    pairs = sorted(rows.items()) if hasattr(rows, "items") else rows
    previous = ""
    for key, candidates in pairs:
        if key <= previous or not candidates or len(candidates) > MAX_RECORDS_PER_KEY:
            raise ValueError(f"invalid sorted binary key or record count: {key!r}")
        previous = key
        index += INDEX.pack(strings.add(key), len(records) // RECORD.size, len(candidates))
        for row in candidates:
            category = row["category"]
            if not category:
                raise ValueError(f"empty binary category for {key!r}")
            if category not in category_ids:
                category_ids[category] = len(category_ids)
                categories += UInt32.pack(strings.add(category))
            context = row.get("context", ())
            if any("\x1f" in tag or not tag for tag in context):
                raise ValueError(f"invalid binary context for {key!r}")
            modes = row["modes"]
            if not modes.get("standard"):
                raise ValueError(f"missing standard binary candidate for {key!r}")
            alternatives = row.get("alternatives", ())
            if any("\x1f" in candidate or not candidate for candidate in alternatives):
                raise ValueError(f"invalid binary alternative for {key!r}")
            priority = row.get("priority", 0)
            row_flags = row.get("flags", ())
            flags = encode_flags(row_flags) | (ALIAS if row.get("rank", priority) < priority else 0)
            if row.get("kind") in {"name", "phrase"} or "slang" in row_flags:
                flags |= SAFE_SEGMENT
            labels = category_slots(category) | set(row.get("slotTypes", ()))
            slot_types = sum(1 << SLOT_INDEX[slot] for slot in labels)
            if category.startswith("media."):
                series = {row.get("seriesId"), *row.get("relatedSeriesIds", ())}
                if slot_types & WORK_SLOTS:
                    series.add(row.get("id"))
                series.discard(None)
                series.discard("")
                if series:
                    relations += RELATION.pack(len(records) // RECORD.size, strings.add("\x1f".join(sorted(series))))
            records += RECORD.pack(
                strings.add(row.get("source", key)), category_ids[category] | flags,
                strings.add("\x1f".join(sorted(set(context)))), priority,
                *(strings.add(modes.get(mode, "")) for mode in MODES),
                strings.add("\x1f".join(alternatives)), slot_types,
            )
    rules = bytearray()
    for template in sorted(templates, key=lambda item: (-item["priority"], item["id"])):
        pattern = template["pattern"]
        variables = VARIABLE.findall(pattern)
        if not 0 < len(variables) <= 4:
            raise ValueError(f"invalid native template: {template['id']}")
        slots = sum((SLOT_INDEX[template["slots"][name]] + 1) << (8 * index) for index, name in enumerate(variables))
        rules += TEMPLATE.pack(strings.add(pattern), strings.add(normalize(pattern, source_language)),
                               strings.add(template["category"]), slots,
                               *(strings.add(template["modes"].get(mode, "")) for mode in MODES))
    index_offset = HEADER.size
    records_offset = index_offset + len(index)
    categories_offset = records_offset + len(records)
    strings_offset = categories_offset + len(categories) + len(rules) + len(relations)
    file_size = strings_offset + len(strings.data)
    if file_size >= 1 << 31:
        raise ValueError("binary file exceeds the signed 32-bit seek range")
    header_fields = (
        MAGIC, FORMAT_VERSION, HEADER.size, 0x01020304,
        len(index) // INDEX.size, len(records) // RECORD.size, len(category_ids),
        index_offset, records_offset, categories_offset, strings_offset, file_size,
    )
    extension = struct.pack("<II24x", len(rules) // TEMPLATE.size, len(relations) // RELATION.size)
    checksum = zlib.crc32(HEADER.pack(*header_fields, 0, version_offset, MAX_TEXT_BYTES, language_offset, extension))
    for section in (index, records, categories, rules, relations, strings.data):
        checksum = zlib.crc32(section, checksum)
    header = HEADER.pack(*header_fields, checksum, version_offset, MAX_TEXT_BYTES, language_offset, extension)
    with Path(path).open("wb") as output:
        for section in (header, index, records, categories, rules, relations, strings.data):
            output.write(section)

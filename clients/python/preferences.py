import json
import os
import tempfile
from pathlib import Path


class LocalPreferences:
    def __init__(self, path=None, *, enabled_learning=False):
        self.path = Path(path) if path else None
        self.enabled_learning = enabled_learning
        self.entries = []
        self.choices = {}
        self.revision = 0
        if self.path and self.path.is_file():
            if self.path.stat().st_size > 16 * 1024 * 1024:
                raise ValueError("Custom dictionary file exceeds size limit")
            self.import_data(json.loads(self.path.read_text(encoding="utf-8")), persist=False)

    def import_data(self, data, *, persist=True):
        if not isinstance(data, dict):
            raise ValueError("Invalid custom dictionary")
        entries = data.get("custom_entries", [])
        if not isinstance(entries, list) or len(entries) > 2000:
            raise ValueError("Invalid custom dictionary size")
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("Invalid custom dictionary entry")
            for language in ("ja", "en"):
                if (not isinstance(entry.get(language), str) or not 0 < len(entry[language]) <= 1024
                        or any(0xD800 <= ord(char) <= 0xDFFF for char in entry[language])):
                    raise ValueError("Invalid custom translation")
            key = (entry["ja"], entry["en"])
            if key in seen or type(entry.get("priority", 1000)) is not int or type(entry.get("enabled", True)) is not bool:
                raise ValueError("Invalid or duplicate custom dictionary entry")
            seen.add(key)
        choices = data.get("choices", {})
        if not isinstance(choices, dict) or len(choices) > 512:
            raise ValueError("Invalid preference history")
        if any(not isinstance(row, dict) or len(row) > 12 or any(type(count) is not int or not 1 <= count <= 20 for count in row.values())
               for row in choices.values()):
            raise ValueError("Invalid preference record")
        self.entries = [dict(entry) for entry in entries]
        self.choices = {key: dict(value) for key, value in choices.items()}
        self.revision += 1
        if persist:
            self.save()

    def export_data(self):
        return {"custom_entries": [dict(entry) for entry in self.entries], "choices": {key: dict(value) for key, value in self.choices.items()}}

    def save(self, path=None):
        path = Path(path) if path else self.path
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=path.parent)
        staging = Path(temporary)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(self.export_data(), file, ensure_ascii=True)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)

    def edit(self, ja, en, *, priority=1000, enabled=True, replace=None):
        data = self.export_data()
        identity = replace or (ja, en)
        data["custom_entries"] = [entry for entry in data["custom_entries"] if (entry["ja"], entry["en"]) != identity]
        data["custom_entries"].append({"ja": ja, "en": en, "priority": priority, "enabled": enabled})
        self.import_data(data)

    def reset(self, *, learning_only=False):
        self.import_data({"custom_entries": self.entries if learning_only else [], "choices": {}})

    def translate(self, text, direction):
        source, target = direction.split("-")
        if {source, target} != {"ja", "en"}:
            return None
        rows = [entry for entry in self.entries if entry.get("enabled", True) and entry[source] == text]
        if rows:
            rank = max(entry.get("priority", 1000) for entry in rows)
            options = {entry[target] for entry in rows if entry.get("priority", 1000) == rank}
            if len(options) == 1:
                return options.pop()
        return None

    def key(self, text, direction, mode):
        return json.dumps((direction, mode, text), ensure_ascii=False, separators=(",", ":"))

    def observe(self, text, direction, mode, chosen, alternatives):
        if not self.enabled_learning or chosen not in alternatives or not 0 < len(text) <= 256 or len(chosen) > 512:
            return
        key = self.key(text, direction, mode)
        options = self.choices.setdefault(key, {})
        if len(options) >= 12 and chosen not in options:
            return
        options[chosen] = min(options.get(chosen, 0) + 1, 20)
        if len(self.choices) > 512:
            self.choices.pop(next(iter(self.choices)))
        self.revision += 1
        self.save()

    def preferred(self, text, direction, mode, alternatives):
        if not self.enabled_learning:
            return None
        choices = self.choices.get(self.key(text, direction, mode), {})
        ranked = sorted(((choices.get(option, 0), option) for option in alternatives), reverse=True)
        if ranked and ranked[0][0] >= 3 and (len(ranked) == 1 or ranked[0][0] - ranked[1][0] >= 2):
            return ranked[0][1]
        return None

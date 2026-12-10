from pathlib import Path
import unicodedata as ud


def main():
    if ud.unidata_version != "15.0.0":
        raise SystemExit("Use Python 3.12 with Unicode data 15.0.0")
    decompositions, values, combining, compositions, words = [], [], [], [], []
    for point in range(0x110000):
        char = chr(point)
        if ud.category(char)[0] in "LN":
            if words and words[-1][1] + 1 == point:
                words[-1][1] = point
            else:
                words.append([point, point])
        if 0xAC00 <= point <= 0xD7A3:
            continue
        expanded = ud.normalize("NFKD", char)
        if expanded != char:
            decompositions.append((point, len(values), len(expanded)))
            values.extend(map(ord, expanded))
        if ud.combining(char):
            combining.append((point, ud.combining(char)))
        canonical = ud.decomposition(char).split()
        if len(canonical) == 2 and not canonical[0].startswith("<"):
            first, second = (int(value, 16) for value in canonical)
            if ud.normalize("NFC", chr(first) + chr(second)) == char:
                compositions.append((first, second, point))

    definitions = ["constexpr char32_t decomposition_values[] = {\n" + "\n".join(
        "    " + ", ".join(f"0x{value:X}" for value in values[index:index + 16]) + ","
        for index in range(0, len(values), 16)
    ) + "\n};"]
    for name, row_type, rows in (
        ("decompositions", "Decomposition", decompositions),
        ("combining_classes", "CombiningClass", combining),
        ("compositions", "Composition", sorted(compositions)),
        ("word_characters", "Range", words),
    ):
        definitions.append(f"constexpr {row_type} {name}[] = {{\n" + "\n".join(
            "    {" + ", ".join(f"0x{value:X}" for value in row) + "}," for row in rows
        ) + "\n};")
    path = Path(__file__).resolve().parents[1] / "clients/cpp/src/unicode_data.inc"
    path.write_text("\n\n".join(definitions) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

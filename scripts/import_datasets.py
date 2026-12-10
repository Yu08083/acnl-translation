import argparse
import gzip
import hashlib
import json
import re
import shutil
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
CATALOG = DATA / 'sources' / 'catalog.json'
ACNL_CHECKS = DATA / 'sources' / 'snapshots' / 'acnl-localization-checks.json'
JM_SOURCE = 'https://www.edrdg.org/pub/Nihongo/JMdict_e.gz'
JM_ENTRIES = DATA / 'general' / 'jmdict.jsonl.gz'
JM_RETIRED = DATA / 'sources' / 'jmdict-retired.json'
SHEET_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
OFFICE_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
VALID_TEXT = re.compile(r'[^\x00-\x1f\x7f\ud800-\udfff]{1,240}\Z')
EN_KEY = re.compile(r"[A-Za-z0-9][\w .'’&+–/-]{0,68}[\w.'’]\Z|[A-Za-z0-9]\Z")
RUBY = re.compile(r'_x000[eE]_(?:_x[0-9a-fA-F]{4}_| )+[ぁ-ゖァ-ヺー]+(?=[一-龯々])')
PLACEHOLDERS = {'-', '―', '??', '???', '?', '–', '—'}


def write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary.write((json.dumps(document, ensure_ascii=False, indent=2) + '\n').encode())
    Path(temporary.name).replace(path)


def write_records(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        staged = Path(temporary.name)
        try:
            if path.suffix == '.gz':
                with gzip.GzipFile(fileobj=temporary, filename='', mode='wb', mtime=0, compresslevel=6) as compressed:
                    count = stream_records(compressed, records)
            else:
                count = stream_records(temporary, records)
            temporary.close()
            staged.replace(path)
        finally:
            temporary.close()
            staged.unlink(missing_ok=True)
    print(f'{path.relative_to(ROOT)} {count}')


def stream_records(destination, records):
    count = 0
    for record in records:
        destination.write((json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n').encode())
        count += 1
    return count


def digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def download(url, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=90) as reply:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
            shutil.copyfileobj(reply, target)
    Path(target.name).replace(path)


def unique_text(values):
    result = {}
    for value in values:
        if value and VALID_TEXT.fullmatch(value := value.strip()) and value not in PLACEHOLDERS:
            result.setdefault(value, None)
    return list(result)


def record(identity, category, ja, en, *, source, license_id, verified, priority, kind='term', context=()):
    return {
        'id': identity, 'category': category, 'languages': {'ja': ja, 'en': en}, 'kind': kind,
        'context': list(context), 'priority': priority, 'register': 'standard', 'verified': verified,
        'source': source, 'license': license_id,
    }


def jmdict_version(path):
    with gzip.open(path, 'rb') as source:
        date = re.search(rb'JMdict created: (\d{4}-\d{2}-\d{2})', source.read(65536))
    if date is None:
        raise ValueError('JMdict version date missing')
    return date.group(1).decode()


def common(element, tag):
    return any(mark in {'news1', 'ichi1', 'spec1', 'spec2', 'gai1'} for mark in texts(element, tag))


def texts(element, tag):
    return [node.text for node in element.findall(tag) if node.text]


def jmdict_forms(entry, sense):
    restricted_kanji = set(texts(sense, 'stagk'))
    restricted_reading = set(texts(sense, 'stagr'))
    kanji = [(node.findtext('keb'), common(node, 'ke_pri')) for node in entry.findall('k_ele')]
    forms = [(value, frequent) for value, frequent in kanji if not restricted_kanji or value in restricted_kanji]
    form_names = {value for value, _ in forms}
    readings, readable_forms = [], set()
    for node in entry.findall('r_ele'):
        value = node.findtext('reb')
        if restricted_reading and value not in restricted_reading:
            continue
        restrictions = set(texts(node, 're_restr')) or form_names
        available_forms = set() if node.find('re_nokanji') is not None else form_names.intersection(restrictions)
        if restricted_kanji and not available_forms:
            continue
        readable_forms.update(available_forms)
        readings.append((value, common(node, 're_pri')))
    if restricted_reading:
        forms = [(value, frequent) for value, frequent in forms if value in readable_forms]
    return forms, readings


def jmdict_senses(entry):
    entry_id = entry.findtext('ent_seq')
    parts_of_speech = []
    for ordinal, sense in enumerate(entry.findall('sense'), 1):
        parts_of_speech = texts(sense, 'pos') or parts_of_speech
        tags = texts(sense, 'misc')
        gloss_nodes = sense.findall('gloss')
        glosses = [node.text for node in gloss_nodes]
        en = unique_text(glosses)
        forms, readings = jmdict_forms(entry, sense)
        kana_preferred = 'word usually written using kana alone' in tags
        ordered_forms = readings + forms if kana_preferred else forms + readings
        ja = unique_text(value for value, _ in ordered_forms)
        if not ja or not en:
            continue
        frequency = any(frequent for _, frequent in ordered_forms)
        flags = ['offensive'] if any('vulgar' in tag or 'derogatory' in tag for tag in tags) else []
        register = next((name for wanted, name in (
            ({'slang', 'Internet slang'}, 'slang'),
            ({'colloquial', 'familiar language'}, 'casual'),
            ({'polite (teineigo) language', 'honorific or respectful (sonkeigo) language'}, 'formal'),
        ) if wanted.intersection(tags)), 'standard')
        period = next((tag for tag in tags if tag in {'archaic', 'obsolete term', 'dated term', 'historical term'}), '')
        reverse_keys = [
            value for value in unique_text(node.text for node in gloss_nodes if node.get('g_type') != 'expl')
            if EN_KEY.fullmatch(value) and len(value.split()) <= 6
        ]
        result = record(
            f'jmdict.{entry_id}.{ordinal}', 'general', {'default': ja[0], 'aliases': ja[1:]},
            {'default': en[0], 'alternatives': en[1:], 'keys': reverse_keys},
            source='jmdict', license_id='CC-BY-SA-4.0', verified=False, priority=15 if frequency else 5,
        )
        result['register'] = register
        if parts_of_speech:
            result['pos'] = parts_of_speech
        if period:
            result['period'] = period
        if flags:
            result['flags'] = flags
        yield result


def iter_jmdict(path):
    with gzip.open(path, 'rb') as source:
        parser = ET.iterparse(source, events=('start', 'end'))
        _, root = next(parser)
        for event, entry in parser:
            if event == 'end' and entry.tag == 'entry':
                yield from jmdict_senses(entry)
                root.clear()


def sense_signature(entry):
    languages = entry['languages']
    gloss = languages['en']
    spellings = languages['ja']
    english = tuple(sorted(set([gloss['default'], *gloss.get('alternatives', ())])))
    japanese = tuple(sorted(set([spellings['default'], *spellings.get('aliases', ())])))
    return entry['id'], english, japanese


class SenseHistory:
    def __init__(self):
        self.reserved = {}
        self.matches = defaultdict(list)
        self.reused = set()
        if JM_ENTRIES.is_file():
            with gzip.open(JM_ENTRIES, 'rt', encoding='utf-8') as prior:
                for line in prior:
                    self.add(*sense_signature(json.loads(line)))
        if JM_RETIRED.is_file():
            for identity, english, japanese in json.loads(JM_RETIRED.read_text(encoding='utf-8')):
                self.add(identity, tuple(english), tuple(japanese))
        self.existing = set(self.reserved)

    def add(self, identity, english, japanese):
        series, suffix = identity.rsplit('.', 1)
        self.reserved[series] = max(int(suffix), self.reserved.get(series, 0))
        self.matches[series, english].append((identity, japanese))

    def stable_records(self, records):
        for entry in records:
            identity, english, japanese = sense_signature(entry)
            series, suffix = identity.rsplit('.', 1)
            matches = [pair for pair in self.matches.get((series, english), ()) if pair[0] not in self.reused]
            candidates = sorted(matches, key=lambda pair: (
                pair[1] != japanese, pair[0] != identity, int(pair[0].rsplit('.', 1)[1]),
            ))
            if candidates:
                identity = candidates[0][0]
                self.reused.add(identity)
            elif series in self.existing:
                self.reserved[series] += 1
                identity = f'{series}.{self.reserved[series]}'
            else:
                self.reserved[series] = int(suffix)
            entry['id'] = identity
            yield entry

    def retired(self):
        return sorted(
            (identity, english, japanese)
            for (_, english), matches in self.matches.items()
            for identity, japanese in matches if identity not in self.reused
        )


def workbook_rows(path):
    with ZipFile(path) as workbook:
        relationships = ET.fromstring(workbook.read('xl/_rels/workbook.xml.rels'))
        targets = {link.get('Id'): link.get('Target') for link in relationships}
        shared = ET.fromstring(workbook.read('xl/sharedStrings.xml'))
        strings = [''.join(node.itertext()) for node in shared]
        sheets = ET.fromstring(workbook.read('xl/workbook.xml')).find(f'{{{SHEET_NS}}}sheets')
        for sheet in sheets:
            target = targets[sheet.get(f'{{{OFFICE_REL}}}id')]
            rows = []
            for row in ET.fromstring(workbook.read('xl/' + target)).iterfind(f'.//{{{SHEET_NS}}}row'):
                cells = {}
                for cell in row:
                    value = cell.findtext(f'{{{SHEET_NS}}}v')
                    if value is not None:
                        if cell.get('t') == 's':
                            value = strings[int(value)]
                        cells[cell.get('r').rstrip('0123456789')] = value
                rows.append(cells)
            yield sheet.get('name'), rows


def acnl_text(value):
    value = RUBY.sub('', value)
    if re.search(r'_x[0-9a-fA-F]{4}_', value):
        return ''
    return value.strip()


SHEET_CATEGORIES = {
    'Item category': ('furniture-sets', 'set'),
    'Public work project': ('public-works', 'project'),
    'Harvest Festival food': ('food', 'harvest'),
    'Fashion look': ('fashion', 'look'),
    'Island Tours': ('tours', 'tour'),
    'Emotion': ('reactions', 'emotion'),
    'Badges (Male)': ('badges', 'badge'),
    'MEOW Coupon quests': ('amiibo', 'meow'),
}

ITEM_RANGES = (
    (1, 43, 'fruit'), (44, 55, 'plants'), (56, 99, 'flowers'), (140, 150, 'seashells'),
    (151, 157, 'plants'), (161, 166, 'ore'), (167, 170, 'food'), (2500, 4269, 'furniture'),
    (4940, 4968, 'tools'), (5005, 5018, 'food'), (5170, 5339, 'exteriors'),
)

ITEM_PREFIXES = (
    ('int_ins_', 'insects'), ('int_fsh_', 'fish'), ('int_sea_', 'sea-creatures'), ('int_din_', 'fossils'),
    ('int_hnw_', 'gyroids'), ('wall_', 'wallpaper'), ('carpet_', 'flooring'), ('cap_', 'hats'),
    ('hlmt_', 'hats'), ('tops_', 'clothing'), ('btms_', 'clothing'), ('sock_', 'socks'),
    ('nml_', 'shoes'), ('botH_', 'shoes'), ('botL_', 'shoes'), ('umb_', 'umbrellas'),
    ('acc_', 'accessories'), ('mjk_', 'music'),
    ('letter_', 'stationery'), ('brm_', 'photos'), ('int_bromide_', 'photos'), ('int_art_', 'art'),
    ('int_shl_', 'seashells'), ('int_fru_', 'fruit'),
)


def item_category(number, code, en):
    if 4940 <= number <= 4968:
        if en.startswith('golden '):
            return 'gold-tools'
        if en.startswith('silver '):
            return 'silver-tools'
    if 14 <= number <= 18 or en.startswith('perfect '):
        return 'perfect-fruit'
    if 47 <= number <= 54 and en.endswith(' start'):
        return 'shrubs'
    for prefix, category in ITEM_PREFIXES:
        if code.startswith(prefix):
            return category
    return next((category for lower, upper, category in ITEM_RANGES if lower <= number <= upper), 'items')


def acnl_name(identity, category, ja, en, *, source='acnl-sheet', priority=35, context=('acnl',)):
    license_id = 'CC-BY-4.0' if source == 'acnl-sheet' else 'CC-BY-SA-4.0'
    result = record(f'acnl.{identity}', f'acnl.{category.replace("-", "_")}', {'default': ja}, {'default': en},
                    source=source, license_id=license_id, verified=True, priority=priority, kind='name', context=context)
    slots = [tag for tag in context if tag in {'item', 'resident', 'npc', 'place'}]
    if slots:
        result['slotTypes'] = slots
    return result


def person_name(identity, person_type, ja, en, correction=None):
    if correction:
        ja, en = correction['ja'], correction['en']
    result = acnl_name(identity, 'npcs' if person_type == 'npc' else 'villagers', ja, en,
                       source='nookipedia' if correction else 'acnl-sheet', priority=65, context=('acnl', person_type))
    if correction and 'aliases' in correction:
        result['languages']['en']['aliases'] = correction['aliases']
    return result


def iter_acnl(path, checks):
    people = set()
    known = set()
    for sheet, rows in workbook_rows(path):
        if sheet != 'Item' and sheet not in SHEET_CATEGORIES:
            continue
        columns = {label: column for column, label in rows[0].items()}
        for row in rows[1:]:
            sequence = row.get(columns['#'], '')
            if not re.fullmatch(r'\d+(?:\.0)?', sequence):
                continue
            number = int(sequence.split('.')[0])
            ja = acnl_text(row.get(columns['Japanese'], ''))
            en = acnl_text(row.get(columns['English (US)'], ''))
            if not unique_text([ja]) or not unique_text([en]):
                continue
            if re.fullmatch(r'\d+ (?:Bells|turnips)|fortune \d+|\d+ MEOW Coupons?', en):
                continue
            if sheet == 'Item':
                code = row.get(columns['id'], '')
                category = item_category(number, code, en)
                priority, context = 45, ('acnl', 'item')
                if code.startswith(('brm_', 'int_bromide_')):
                    category = 'photos'
                    if code not in people and ja.endswith('のしゃしん') and en.endswith("'s pic"):
                        people.add(code)
                        person_type = 'npc' if code.startswith('int_bromide_') else 'resident'
                        yield person_name(f'person.{code.lower()}', person_type,
                                          ja.removesuffix('のしゃしん'), en.removesuffix("'s pic"),
                                          checks['corrections'].get(code))
                group = 'item'
            else:
                category, group = SHEET_CATEGORIES[sheet]
                priority, context = 35, ('acnl',)
            key = category, ja.casefold(), en.casefold()
            if key in known:
                continue
            known.add(key)
            yield acnl_name(f'{group}.{number:05d}', category, ja, en, priority=priority, context=context)
    for extra in checks['additional']:
        yield person_name(extra['id'], extra['type'], extra['ja'], extra['en'], extra)


def import_jmdict(path, catalog, refresh):
    source = catalog['jmdict']
    history = SenseHistory()
    if not refresh:
        if digest(path) != source['sha256'] or jmdict_version(path) != source['version']:
            raise ValueError('JMdict snapshot does not match data/sources/catalog.json')
        write_records(JM_ENTRIES, history.stable_records(iter_jmdict(path)))
        retired = history.retired()
        if retired:
            write_json(JM_RETIRED, retired)
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory) / path.name
        download(JM_SOURCE, staged)
        version, checksum = jmdict_version(staged), digest(staged)
        if version < source['version']:
            raise ValueError('JMdict download predates the current source snapshot')
        write_records(JM_ENTRIES, history.stable_records(iter_jmdict(staged)))
        write_json(JM_RETIRED, history.retired())
        staged.replace(path)
        source.update(version=version, sha256=checksum)


def import_acnl(path, catalog):
    source = catalog['acnl-sheet']
    if digest(path) != source['sha256']:
        raise ValueError('ACNL workbook does not match data/sources/catalog.json')
    if digest(ACNL_CHECKS) != catalog['nookipedia']['sha256']:
        raise ValueError('ACNL localization checks do not match data/sources/catalog.json')
    checks = json.loads(ACNL_CHECKS.read_text(encoding='utf-8'))
    projects = defaultdict(list)
    for entry in iter_acnl(path, checks):
        category = entry['category'].split('.', 1)[1].replace('_', '-')
        projects[category].append(entry)
    for category, rows in sorted(projects.items()):
        write_records(DATA / 'acnl' / category / 'sheet.jsonl', rows)


def main():
    cli = argparse.ArgumentParser(description='Import pinned JMdict and ACNL dictionary sources')
    cli.add_argument('--jmdict-source', type=Path, default=DATA / 'sources' / 'snapshots' / 'JMdict_e.gz')
    cli.add_argument('--refresh-jmdict', action='store_true')
    cli.add_argument('--acnl-source', type=Path)
    cli.add_argument('--only-acnl', action='store_true')
    args = cli.parse_args()
    if args.only_acnl and not args.acnl_source:
        cli.error('--only-acnl requires --acnl-source')
    catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
    if not args.only_acnl:
        import_jmdict(args.jmdict_source, catalog, args.refresh_jmdict)
    if args.acnl_source:
        import_acnl(args.acnl_source, catalog)
    if args.refresh_jmdict and not args.only_acnl:
        write_json(CATALOG, catalog)


if __name__ == '__main__':
    main()

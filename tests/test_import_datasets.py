import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import import_datasets as importer


def vocabulary(identity, japanese, english):
    return {'id': identity, 'languages': {'ja': {'default': japanese}, 'en': {'default': english}}}


class ImportTests(unittest.TestCase):
    def test_source_pins(self):
        catalog = json.loads(importer.CATALOG.read_text(encoding='utf-8'))
        source = importer.DATA / 'sources' / 'snapshots' / 'JMdict_e.gz'
        self.assertEqual(importer.digest(source), catalog['jmdict']['sha256'])
        self.assertEqual(importer.jmdict_version(source), catalog['jmdict']['version'])
        self.assertEqual(importer.digest(importer.ACNL_CHECKS), catalog['nookipedia']['sha256'])

    def test_restricted_reading_and_explanation(self):
        entry = ElementTree.fromstring('''
            <entry><ent_seq>123</ent_seq>
                <k_ele><keb>異字</keb></k_ele><k_ele><keb>別表記</keb></k_ele>
                <r_ele><reb>いじ</reb><re_restr>異字</re_restr></r_ele>
                <r_ele><reb>べつひょうき</reb><re_restr>別表記</re_restr></r_ele>
                <sense><stagr>いじ</stagr><pos>noun</pos><misc>Internet slang</misc>
                    <gloss>variant character</gloss><gloss g_type="expl">a kind of character</gloss>
                </sense>
            </entry>
        ''')
        row, = importer.jmdict_senses(entry)
        self.assertEqual(row['languages']['ja'], {'default': '異字', 'aliases': ['いじ']})
        self.assertEqual(row['languages']['en']['keys'], ['variant character'])
        self.assertEqual(row['pos'], ['noun'])
        self.assertEqual(row['register'], 'slang')

    def test_stable_sense_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            previous = Path(directory) / 'previous.jsonl.gz'
            retired = Path(directory) / 'retired.json'
            with gzip.open(previous, 'wt', encoding='utf-8') as output:
                for row in [vocabulary('jmdict.123.1', 'あ', 'first'), vocabulary('jmdict.123.2', 'い', 'second')]:
                    output.write(json.dumps(row) + '\n')
            retired.write_text(json.dumps([['jmdict.123.3', ['old'], ['ふるい']]]), encoding='utf-8')
            with patch.multiple(importer, JM_ENTRIES=previous, JM_RETIRED=retired):
                history = importer.SenseHistory()
            next_rows = [
                vocabulary('jmdict.123.1', 'い', 'second'), vocabulary('jmdict.123.2', 'う', 'new'),
                vocabulary('jmdict.123.3', 'あ', 'first'),
            ]
            self.assertEqual(
                [row['id'] for row in history.stable_records(next_rows)],
                ['jmdict.123.2', 'jmdict.123.4', 'jmdict.123.1'],
            )
            self.assertEqual(history.retired(), [('jmdict.123.3', ('old',), ('ふるい',))])

    def test_acnl_cross_checked_roster(self):
        path = importer.DATA / 'acnl' / 'villagers' / 'sheet.jsonl'
        with path.open(encoding='utf-8') as source:
            roster = {row['languages']['en']['default']: row['languages']['ja']['default']
                      for row in map(json.loads, source)}
        self.assertEqual(len(roster), 399)
        self.assertEqual(roster['W. Link'], 'ウルフリンク')
        self.assertEqual(roster['Sprinkle'], 'フラッペ')
        self.assertEqual(roster['Filly'], '7ごう')
        self.assertEqual(roster['Holden'], 'のりぼう')


if __name__ == '__main__':
    unittest.main()

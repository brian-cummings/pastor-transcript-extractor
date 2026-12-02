import sqlite3
import tempfile
import unittest
from pathlib import Path

from pastor_transcript_extractor.benchmark_explainer import data
from pastor_transcript_extractor.dossier.export import export, file_name
from pastor_transcript_extractor.speaker_registry import proper_case_person_name


class ProperCaseNameTests(unittest.TestCase):
    def test_all_caps_and_lower_case_words_become_proper_case(self):
        cases = {
            'DANNY WELLS': 'Danny Wells',
            'danny wells': 'Danny Wells',
            'JOHN MCDONALD': 'John McDonald',
            "MARY-ANNE O'BRIEN": "Mary-Anne O'Brien",
            'J. R. SMITH III': 'J. R. Smith III',
        }
        for raw, expected in cases.items():
            self.assertEqual(proper_case_person_name(raw), expected)

    def test_mixed_case_words_are_kept(self):
        self.assertEqual(proper_case_person_name('DeWitt McDonald'), 'DeWitt McDonald')

    def test_saved_name_keeps_profile_marker(self):
        self.assertEqual(data.display_pastor_name('DANNY WELLS (profile 120)'), 'Danny Wells (profile 120)')
        self.assertEqual(data.display_pastor_name('profile 7'), 'profile 7')
        self.assertEqual(file_name('DANNY WELLS (profile 120)', 'Peachtree Hills'),
                         'Danny Wells - Peachtree Hills dossier.md')

    def test_pastor_names_proper_cases_labels_and_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / 'db.sqlite'
            connection = sqlite3.connect(database)
            connection.executescript("""
                CREATE TABLE speaker_profiles (id INTEGER PRIMARY KEY, display_label TEXT);
                CREATE TABLE speaker_name_claims (id INTEGER PRIMARY KEY, display_name TEXT);
                CREATE TABLE profile_name_claim_events (id INTEGER PRIMARY KEY, profile_id INTEGER,
                                                        claim_id INTEGER, action TEXT);
                INSERT INTO speaker_profiles VALUES (1, 'JANE DOE'), (2, NULL), (3, NULL);
                INSERT INTO speaker_name_claims VALUES (10, 'DANNY WELLS');
                INSERT INTO profile_name_claim_events VALUES (1, 2, 10, 'attach');
            """)
            connection.commit()
            connection.close()
            names = data.pastor_names(database, ['p1', 'p2', 'p3'])
        self.assertEqual(names, {'p1': 'Jane Doe', 'p2': 'Danny Wells (profile 2)', 'p3': 'profile 3'})

    def test_export_replaces_a_differently_cased_old_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, output = Path(tmp) / 'dossier', Path(tmp) / 'out'
            (root / 'v1' / 'profile-120').mkdir(parents=True)
            (root / 'v1' / 'INDEX.md').write_text('[DOSSIER.md](profile-120/DOSSIER.md)', encoding='utf-8')
            (root / 'v1' / 'profile-120' / 'dossier.json').write_text(
                '{"name": "DANNY WELLS (profile 120)", "concerns": "v1"}', encoding='utf-8')
            (root / 'v1' / 'profile-120' / 'DOSSIER.md').write_text('new', encoding='utf-8')
            output.mkdir()
            (output / 'DANNY WELLS - Church dossier.md').write_text('old', encoding='utf-8')
            written = export(root, {'version': 'v1', 'church': 'Church'}, output)
            self.assertEqual([p.name for p in output.iterdir()], ['Danny Wells - Church dossier.md'])
            self.assertEqual(written[0].read_text(encoding='utf-8'), 'new')


if __name__ == '__main__':
    unittest.main()

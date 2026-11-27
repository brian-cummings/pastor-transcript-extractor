import tempfile
import unittest
from collections import Counter
from datetime import date
from pathlib import Path

from pastor_transcript_extractor.church_fit import eligibility


class EligibilityTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'eligibility' / 'peachtree-hills.json'

    def tearDown(self):
        self.dir.cleanup()

    def test_benchmark_pastors_are_always_ineligible(self):
        book = dict(entries={'p5': dict(kind='permanent', reason='x')})
        out = eligibility.ineligible(book, date(2026, 11, 26), ['p1', 'b65', 'p5'])
        self.assertEqual(sorted(out), ['b65', 'p5'])
        self.assertEqual(out['b65']['rule'], 'benchmark')
        self.assertNotIn('rule', out['p5'])

    def test_church_slug_drops_the_version(self):
        self.assertEqual(eligibility.church_slug('peachtree-hills-v4'), 'peachtree-hills')

    def test_tenure_counts_two_years_from_the_end_of_a_partial_date(self):
        self.assertEqual(eligibility.mark(self.path, 'p57', permanent=False, until=None, started='2025-03',
                                         reason='Started March 2025')['until'], '2027-03-31')
        self.assertEqual(eligibility.mark(self.path, 'p58', permanent=False, until=None, started='2025',
                                         reason='Started 2025')['until'], '2027-12-31')
        self.assertEqual(eligibility.mark(self.path, 'p59', permanent=False, until=None, started='2024-02-29',
                                         reason='Leap day')['until'], '2026-02-28')

    def test_status_today(self):
        eligibility.mark(self.path, 'p57', permanent=False, until=None, started='2025-03', reason='x')
        eligibility.mark(self.path, 'p60', permanent=True, until=None, started=None, reason='Known to Brian')
        book = eligibility.load(self.path)
        self.assertEqual(eligibility.status(book['entries']['p57'], date(2026, 11, 26)), 'until 2027-03-31')
        self.assertEqual(eligibility.status(book['entries']['p57'], date(2027, 3, 31)), 'eligible')
        self.assertEqual(eligibility.status(book['entries']['p60'], date(2030, 1, 1)), 'permanent')
        self.assertEqual(eligibility.status(None, date(2026, 1, 1)), 'eligible')
        self.assertEqual(sorted(eligibility.ineligible(book, date(2026, 11, 26))), ['p57', 'p60'])
        self.assertTrue(eligibility.clear(self.path, 'p57'))
        self.assertEqual(sorted(eligibility.load(self.path)['entries']), ['p60'])

    def test_needs_exactly_one_kind_and_a_reason(self):
        for kwargs in (dict(permanent=True, until='2027-01', started=None, reason='x'),
                       dict(permanent=False, until=None, started=None, reason='x'),
                       dict(permanent=True, until=None, started=None, reason=' ')):
            with self.assertRaises(ValueError):
                eligibility.mark(self.path, 'p57', **kwargs)
        with self.assertRaises(ValueError):
            eligibility.mark(self.path, 'Jason', permanent=True, until=None, started=None, reason='x')

    def test_prompt_lists_each_pastor_with_their_channels(self):
        text = eligibility.research_prompt(
            [dict(pastor='p57', name='Jason Shaw', rank=17, churches=Counter({'Livingston SDA Fellowship, https://www.youtube.com/@livingston': 14, 'Guest, https://www.youtube.com/@g': 1}))],
            church='Peachtree Hills SDA Church of Newnan', today=date(2026, 11, 26))
        self.assertIn('| p57 | Jason Shaw | 17 | Livingston SDA Fellowship, https://www.youtube.com/@livingston (14 sermons); Guest, https://www.youtube.com/@g (1 sermon) |', text)
        self.assertIn('| Key | Pastor | Current church or district', text)


if __name__ == '__main__':
    unittest.main()

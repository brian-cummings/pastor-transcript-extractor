import unittest

from pastor_transcript_extractor.dossier import sermon_input


def block(ordinal, **signals):
    return dict(ordinal=ordinal, block_id=ordinal, start_seconds=60.0 * ordinal, end_seconds=60.0 * ordinal + 60,
                text=f'text of block {ordinal}', signals=signals)


class SermonInputTests(unittest.TestCase):
    def test_text_goes_only_to_signal_blocks_each_topics_peak_and_the_ends(self):
        blocks = [block(0, **{'T:jesus_person_work': 0.6}),
                  block(1, **{'T:jesus_person_work': 0.9}),                    # peak of the topic
                  block(2, **{'T:jesus_person_work': 0.7}),
                  block(3, **{'S:divine_grace_initiative': 0.95}),             # salvation leaf
                  block(4, **{'M:quotation': 0.99}),                           # a source alone: outline only
                  block(5, **{'L:witness': 0.85}),                             # an ask
                  block(6, **{'T:jesus_person_work': 0.6})]
        built = sermon_input.build(dict(blocks=blocks))
        self.assertEqual([e['ordinal'] for e in built['excerpts']], [0, 1, 3, 5, 6])
        self.assertEqual(len(built['outline']), 7)
        self.assertIn('uses: quotation', built['outline'][4])
        self.assertNotIn('[text below]', built['outline'][4])
        self.assertEqual(built['stats']['text_blocks'], 5)


if __name__ == '__main__':
    unittest.main()

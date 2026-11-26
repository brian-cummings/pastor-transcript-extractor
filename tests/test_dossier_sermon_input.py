import unittest

from pastor_transcript_extractor.dossier import sermon_input


def block(ordinal, **signals):
    return dict(ordinal=ordinal, block_id=ordinal, start_seconds=60.0 * ordinal, end_seconds=60.0 * ordinal + 60,
                text=f'text of   block {ordinal}', signals=signals)


class SermonInputTests(unittest.TestCase):
    def test_every_block_is_sent_in_order_headed_by_its_saved_labels(self):
        blocks = [block(2, **{'H:exegetical_exposition': 0.93}),                       # exposition, no leaf
                  block(0, **{'T:jesus_person_work': 0.9, 'S:divine_grace_initiative': 0.95}),
                  block(1, **{'M:quotation': 0.99, 'L:witness': 0.2})]
        built = sermon_input.build(dict(blocks=blocks))
        self.assertEqual([e['ordinal'] for e in built['excerpts']], [0, 1, 2])
        self.assertEqual(built['excerpts'][0]['labels'], 'topics: jesus person work; salvation: divine grace initiative')
        self.assertEqual(built['excerpts'][1]['labels'], 'uses: quotation')                 # below-floor ask left out
        self.assertEqual(built['excerpts'][2]['labels'], 'style: exegetical exposition')
        self.assertEqual(built['excerpts'][0]['text'], 'text of block 0')
        self.assertEqual(built['stats']['words_sent'], built['stats']['words'])
        self.assertEqual(built['version'], 'full-text-v2')


if __name__ == '__main__':
    unittest.main()

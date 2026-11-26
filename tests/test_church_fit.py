import unittest

from pastor_transcript_extractor.church_fit import reading


def _blocks(share, name, n=20, extra=None):
    return {'blocks': [{'start_seconds': i * 60.0, 'text': f'b{i}',
                        'signals': {name: 0.9 if i < share * n else 0.1, **(extra or {})}} for i in range(n)]}


class ChurchFitTests(unittest.TestCase):
    def test_ranks_on_want_concerns_and_lists_avoid_matches_without_netting_them(self):
        concerns = {'version': 't', 'importance_weights': {'high': 2, 'medium': 1}, 'concerns': [
            {'id': 'W', 'kind': 'want', 'name': 'w', 'importance': 'high', 'for': ['L:serve'], 'against': []},
            {'id': 'A', 'kind': 'avoid', 'name': 'a', 'importance': 'high', 'for': ['L:civic_action'], 'against': []}]}
        sermons, scored, video = [], {}, 0
        for p in range(8):
            for _ in range(3):
                video += 1
                sermons.append({'video_id': video, 'pastor': f'p{p}'})
                scored[video] = _blocks(0.05 * p, 'L:serve', extra={'L:civic_action': 0.9 if p == 7 else 0.0})
        sermons.append({'video_id': 999, 'pastor': 'p99'})       # one sermon: left out
        scored[999] = _blocks(1.0, 'L:serve')
        from pastor_transcript_extractor.benchmark_explainer import values
        dims = values.jev_dimensions(scored.values())
        table = values.pastor_values(scored, {}, sermons, dims)
        result = reading(concerns, sermons, scored, {}, table)
        self.assertEqual(result['ranked'][0], 'p7')
        self.assertNotIn('p99', result['pastors'])
        self.assertTrue(result['pastors']['p7']['avoids']['A']['review'])
        self.assertFalse(result['pastors']['p6']['avoids']['A']['review'])

    def test_a_pastor_below_a_floor_concern_ranks_after_everyone_who_meets_it(self):
        from pastor_transcript_extractor.benchmark_explainer import values
        def concerns(floor):
            return {'version': 't', 'importance_weights': {'high': 2, 'medium': 1}, 'concerns': [
                {'id': 'W1', 'kind': 'want', 'name': 'w1', 'importance': 'high', 'for': ['T:jesus_person_work'],
                 'against': [], **({'floor': True} if floor else {})},
                {'id': 'W4', 'kind': 'want', 'name': 'w4', 'importance': 'medium', 'for': ['L:witness'], 'against': []}]}
        sermons, scored, video = [], {}, 0
        # p0..p5: typical spread on both; p9: lowest on W1 but far ahead on W4 (Kimbley's shape)
        shape = {f'p{i}': (0.2 + 0.05 * i, 0.1 + 0.02 * i) for i in range(6)} | {'p9': (0.05, 0.9)}
        for pastor, (w1, w4) in shape.items():
            for _ in range(3):
                video += 1
                sermons.append({'video_id': video, 'pastor': pastor})
                scored[video] = {'blocks': [{'start_seconds': i * 60.0, 'text': f'b{i}', 'signals': {
                    'T:jesus_person_work': 0.9 if i < w1 * 20 else 0.1, 'L:witness': 0.9 if i < w4 * 20 else 0.1}}
                    for i in range(20)]}
        table = values.pastor_values(scored, {}, sermons, values.jev_dimensions(scored.values()))
        without = reading(concerns(False), sermons, scored, {}, table)
        with_floor = reading(concerns(True), sermons, scored, {}, table)
        self.assertLess(without['ranked'].index('p9'), len(without['ranked']) - 1)    # compensation lifts him
        meets = [q for q in with_floor['ranked'] if not with_floor['pastors'][q]['below_floor']]
        self.assertTrue(meets)
        self.assertEqual(with_floor['ranked'][:len(meets)], meets)                 # all who meet the floor come first
        self.assertGreater(with_floor['ranked'].index('p9'), with_floor['ranked'].index(meets[-1]))
        self.assertEqual(with_floor['pastors']['p9']['below_floor'], ['W1'])
        self.assertEqual(without['pastors']['p9']['below_floor'], [])                # no floor, no change
        self.assertEqual(with_floor['pastors']['p9']['want_fit'], without['pastors']['p9']['want_fit'])

    def test_breadth_setting_ranks_a_concern_spread_across_sermons_above_one_concentrated_in_a_few(self):
        from pastor_transcript_extractor.benchmark_explainer import values
        def concerns(setting):
            return {'version': 't', 'importance_weights': {'high': 2, 'medium': 1}, **setting, 'concerns': [
                {'id': 'W5', 'kind': 'want', 'name': 'w5', 'importance': 'high', 'for': ['L:serve'], 'against': []}]}
        sermons, scored, video = [], {}, 0
        def add(pastor, shares):
            nonlocal video
            for share in shares:
                video += 1
                sermons.append({'video_id': video, 'pastor': pastor})
                scored[video] = _blocks(share, 'L:serve')
        for i in range(6):
            add(f'p{i}', [0.05 + 0.01 * i] * 4)
        add('p8', [0.6, 0.0, 0.0, 0.0])            # all of it in one sermon (Isreal's shape)
        add('p9', [0.15, 0.15, 0.15, 0.15])        # the same total, in every sermon
        table = values.pastor_values(scored, {}, sermons, values.jev_dimensions(scored.values()))
        before = reading(concerns({}), sermons, scored, {}, table)
        after = reading(concerns({'concern_score': 'share_and_breadth'}), sermons, scored, {}, table)
        self.assertAlmostEqual(before['pastors']['p8']['want_fit'], before['pastors']['p9']['want_fit'])
        self.assertLess(after['ranked'].index('p9'), after['ranked'].index('p8'))
        self.assertNotIn('breadth_z', before['pastors']['p9']['wants']['W5'])          # no setting, no change
        self.assertIsNotNone(after['pastors']['p9']['wants']['W5']['breadth_z'])


if __name__ == '__main__':
    unittest.main()

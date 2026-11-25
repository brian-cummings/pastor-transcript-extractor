import unittest
from types import SimpleNamespace

from pastor_transcript_extractor.speaker_observation_fallback import choose_observation


def _obs(id, start=10.0, end=100.0, extraction=1, video=7):
    return SimpleNamespace(id=id, video_id=video, extraction_result_id=extraction, start_seconds=start,
                           end_seconds=end, input_fingerprint=f'fp{id}')


ARTIFACT = SimpleNamespace(artifact_path='/offline/normalized.wav')


class ChooseObservationTests(unittest.TestCase):
    def choose(self, newest, others, *, clips=None, actions=None, revoked=(), media_local=False, newest_clips=()):
        clips = clips if clips is not None else {}
        actions = actions or {}
        return choose_observation(newest, newest_clips, ARTIFACT, lambda: [newest, *others],
                                  load_clips=lambda artifact, o: clips.get(o.id, ()),
                                  review_action=lambda o: actions.get(o.id), revoked_fingerprints=set(revoked),
                                  media_local=media_local)

    def test_older_reviewed_clips_inside_the_newest_span_are_used_when_audio_is_offline(self):
        # Video 519's shape: observation 367 (865-1602 s) has clips; the newer 3776 (317-2981 s) has none.
        newest, old = _obs(3776, 317.68, 2981.839), _obs(367, 865.829, 1602.4)
        chosen, clips, fallback = self.choose(newest, [old], clips={367: ('c',)}, actions={367: 'qualified_single_speaker'})
        self.assertEqual((chosen.id, clips, fallback.used_observation_id), (367, ('c',), 367))
        self.assertEqual(fallback.newest_fingerprint, 'fp3776')

    def test_newest_is_kept_when_it_has_clips_or_its_audio_is_local(self):
        newest, old = _obs(2), _obs(1, 20, 50)
        for kwargs in (dict(newest_clips=('n',)), dict(media_local=True)):
            chosen, _, fallback = self.choose(newest, [old], clips={1: ('c',)}, **kwargs)
            self.assertEqual((chosen.id, fallback), (2, None))

    def test_legitimate_invalidations_block_the_fallback(self):
        newest = _obs(9)
        cases = {
            'negative review': (_obs(1, 20, 50), dict(actions={1: 'multiple_speakers'})),
            'revoked': (_obs(1, 20, 50), dict(revoked={'fp1'})),
            'other extraction': (_obs(1, 20, 50, extraction=2), {}),
            'outside the newest span': (_obs(1, 5, 50), {}),
            'clips do not verify': (_obs(1, 20, 50), dict(clips={})),
        }
        for name, (old, kwargs) in cases.items():
            with self.subTest(name):
                kwargs = {'clips': {1: ('c',)}, **kwargs}
                chosen, clips, fallback = self.choose(newest, [old], **kwargs)
                self.assertEqual((chosen.id, clips, fallback), (9, (), None))

    def test_the_newest_valid_older_observation_wins(self):
        newest = _obs(9)
        chosen, _, _ = self.choose(newest, [_obs(1, 20, 50), _obs(5, 20, 50)], clips={1: ('a',), 5: ('b',)})
        self.assertEqual(chosen.id, 5)


if __name__ == '__main__':
    unittest.main()

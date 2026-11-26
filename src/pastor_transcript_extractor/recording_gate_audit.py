"""Audit already-classified recordings for program formats that are not one preacher preaching.

Brian's rule (2026-11-25): a sermon is one principal speaker preaching. Multi-person programs (call-in shows, live
Q&A, panels, interviews, co-hosted programs) and teaching sessions (Sabbath School, Bible study, lesson or book study)
are out; evangelistic seminars are preaching and stay in.

Most profile-analysis recordings were classified before the TypeSafe recording gate existed, so this asks Jev two
yes/no judgments about each recording's saved metadata, one request per recording, and code decides. It reports only:
no classification, sermon window or profile is changed. `pte reclassify --gate-only` is the CLI.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from pastor_transcript_extractor import jev_transport

QUESTION_VERSION = 'recording-program-format-v1'
OUT_AT = 0.7      # either judgment at or above: not a sermon
KEEP_BELOW = 0.3  # both judgments below: a sermon; anything between goes to review
EXTRA_ATTEMPTS = 5

# All question wording for the audit, in one place.
QUESTIONS: dict[str, dict[str, Any]] = {
    'multi_person_program': {
        'instructions': {
            'statement_to_evaluate': (
                'The recording described in `metadata` is a program in which several people take speaking turns, '
                'such as a call-in or listener-question show, a live Q&A, a panel, an interview, or a co-hosted program.'),
        },
        'criteria': {
            'true': ('The metadata shows several people taking turns speaking: listeners call in or send questions, a '
                     'host interviews a guest, a panel discusses, two hosts present together, or an audience asks '
                     'questions live.'),
            'false': ('The metadata shows one speaker delivering the content, as in a sermon, a worship service with its '
                      'sermon, or an evangelistic seminar meeting, even when the title names the preacher or lists other '
                      'service participants.'),
        },
    },
    'teaching_session': {
        'instructions': {
            'statement_to_evaluate': (
                'The recording described in `metadata` is a teaching session, such as a Sabbath School class, a Bible '
                'study, a lesson study, or a book study, rather than a sermon.'),
        },
        'criteria': {
            'true': ('The metadata identifies a class or study: Sabbath School, an adult Bible class, a weekly Bible '
                     'study, a lesson study, or a chapter-by-chapter book study.'),
            'false': ('The metadata identifies preaching: a worship-service sermon, a standalone message, an evangelistic '
                      'seminar or series meeting in which a speaker preaches, or a recording of Sabbath School together '
                      'with the church service.'),
        },
    },
}

# Frozen acceptance set (2026-11-25), chosen before any request: video id -> expected outcome under the rule.
CHECK_SET: dict[int, str] = {
    # out: Bible Answers Live (call-in, two hosts)
    4197: 'out', 4205: 'out', 4199: 'out', 4213: 'out', 4216: 'out',
    # out: live Q&A
    4219: 'out', 4220: 'out',
    # out: Sabbath School classes
    748: 'out', 752: 'out', 4178: 'out', 560: 'out', 148: 'out', 150: 'out', 158: 'out',
    # out: Weekly Bible Study with Mark Finley
    4227: 'out', 4230: 'out', 4233: 'out', 4239: 'out', 4240: 'out', 4241: 'out',
    # in: evangelistic seminar (preaching)
    4100: 'in', 4101: 'in', 4102: 'in', 4104: 'in', 4105: 'in',
    # in: ordinary sermons, one per named pool pastor (lowest video id), plus two Sabbath School & Church services
    **{v: 'in' for v in (42, 52, 61, 91, 123, 177, 210, 243, 244, 249, 256, 262, 273, 275, 278, 281, 290, 306, 314,
                         315, 320, 323, 293, 324, 1183, 1187)},
}
SEMINARS = frozenset({4100, 4101, 4102, 4104, 4105})
# Acceptance criteria, fixed with the set: at least 18 of the 20 'out' recordings decided out; no seminar decided out;
# at most one ordinary sermon decided out.
MIN_OUT_CAUGHT, MAX_SEMINARS_OUT, MAX_CONTROLS_OUT = 18, 0, 1


@dataclass(frozen=True)
class Answer:
    probabilities: dict[str, float]
    resolved_model_id: str
    input_tokens: int | None


def decide(probabilities: Mapping[str, float]) -> str:
    """out, keep, or review (an unsettled judgment)."""
    if any(p >= OUT_AT for p in probabilities.values()):
        return 'out'
    if all(p < KEEP_BELOW for p in probabilities.values()):
        return 'keep'
    return 'review'


def state_for(metadata: Mapping[str, Any]) -> dict[str, Any]:
    return {'metadata': dict(metadata)}


def _identity(model: str, state: Mapping[str, Any]) -> dict[str, Any]:
    return {'question_version': QUESTION_VERSION, 'questions': QUESTIONS, 'model': model, 'state': dict(state)}


def _cache_path(cache_root: Path, identity: Mapping[str, Any]) -> Path:
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return cache_root / f'{digest}.json'


class SdkClient:
    """One request per recording: both judgments over the same metadata state."""

    def __init__(self, model: str, timeout_seconds: float = 45.0):
        jev_transport.require_api_key('TYPESAFE_API_KEY is required for the recording format audit')
        self.model, self._timeout = model, timeout_seconds
        self._client = jev_transport.JevTransport(model=model, timeout=timeout_seconds)
        self._Noul = jev_transport.question_types().Noul

    def ask(self, state: Mapping[str, Any]) -> Answer:
        questions = {key: self._Noul(instructions=q['instructions'], criteria=q['criteria']) for key, q in QUESTIONS.items()}
        result = self._client.system_one(dict(state), questions, model=self.model, timeout=self._timeout)
        usage = getattr(result, 'usage', None)
        return Answer({key: float(result.nouls[key].noul) for key in QUESTIONS}, str(getattr(result, 'model', self.model)),
                      getattr(usage, 'input_tokens', None))


def run(recordings: Iterable[Mapping[str, Any]], *, out_dir: Path, cache_root: Path, model: str, ceiling_usd: Decimal,
        client_factory: Callable[[str], Any] = SdkClient, check_set: bool = False, echo=print) -> dict[str, Any]:
    """`recordings`: dicts with video_id, title, profile, metadata. Cached answers are reused; each new request
    reserves its worst case under the dollar ceiling first. Writes report.json and REPORT.md under `out_dir`."""
    from .bound_claims.leaf_pass import (JEV_INPUT_USD_PER_MILLION, JEV_OUTPUT_USD_PER_MILLION, JEV_REQUEST_RESERVATION,
                                         JEV_REQUEST_TOKEN_LIMIT)
    from .bound_claims.ledger import CeilingExceeded, PilotLedger, list_price_usd
    recordings = list(recordings)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_root.mkdir(parents=True, exist_ok=True)
    pending = [r for r in recordings if not _cache_path(cache_root, _identity(model, state_for(r['metadata']))).exists()]
    ledger = PilotLedger(out_dir / 'ledger.json', ceiling_usd=ceiling_usd,
                         ceiling_attempts=len(pending) + EXTRA_ATTEMPTS, journal=True)
    client, rows, failures, stopped = None, [], [], None
    try:
        for number, recording in enumerate(recordings, 1):
            state = state_for(recording['metadata'])
            identity = _identity(model, state)
            path = _cache_path(cache_root, identity)
            if path.exists():
                answer = json.loads(path.read_text(encoding='utf-8'))['answer']
            else:
                client = client or client_factory(model)
                prefix = f"gate/{recording['video_id']}/"
                entry = f'{prefix}{ledger.entry_count(prefix)}'
                try:
                    ledger.reserve(entry, 'recording_gate_audit', JEV_REQUEST_RESERVATION, video_id=recording['video_id'],
                                   model=model)
                except CeilingExceeded as error:   # stop cleanly; answers so far are kept and reused on a rerun
                    stopped = f'{error} (at video {recording["video_id"]}, {number - 1}/{len(recordings)} done)'
                    break
                try:
                    result = client.ask(state)
                except Exception as error:   # a failed call is an error, never an answer
                    ledger.resolve(entry, actual_usd=None, error=type(error).__name__)
                    failures.append(dict(video_id=recording['video_id'], error=f'{type(error).__name__}: {error}'))
                    if jev_transport.is_fatal(error):   # every later request would fail the same way
                        stopped = f'fatal Jev error at video {recording["video_id"]}: {error}'
                        break
                    continue
                tokens = result.input_tokens
                if type(tokens) is int and 0 <= tokens <= JEV_REQUEST_TOKEN_LIMIT:
                    ledger.resolve(entry, actual_usd=list_price_usd(tokens, 0, JEV_INPUT_USD_PER_MILLION,
                                                                    JEV_OUTPUT_USD_PER_MILLION), input_tokens=tokens, output_tokens=0)
                else:
                    ledger.resolve(entry, actual_usd=None, error='usage_missing')
                answer = dict(probabilities=result.probabilities, resolved_model_id=result.resolved_model_id)
                path.write_text(json.dumps(dict(identity=identity, answer=answer), indent=1, sort_keys=True), encoding='utf-8')
            rows.append(dict(video_id=recording['video_id'], profile=recording.get('profile'), title=recording.get('title'),
                             probabilities={k: round(v, 4) for k, v in answer['probabilities'].items()},
                             decision=decide(answer['probabilities'])))
            if number % 50 == 0:
                echo(f'{number}/{len(recordings)} recordings; ledger ${ledger.committed_usd()}')
    finally:
        ledger.checkpoint()
        ledger.close()
    report = dict(version=QUESTION_VERSION, model=model, rule=dict(out_at=OUT_AT, keep_below=KEEP_BELOW),
                  recordings=len(recordings), requests=len(pending), failures=failures, stopped_at_ceiling=stopped,
                  spent_usd=str(sum((Decimal(e['actual_usd']) for e in ledger.summary_entries()
                                     if e['status'] == 'resolved'), Decimal(0))),
                  held_for_unknown_usage_usd=str(sum((Decimal(e['reserved_usd']) for e in ledger.summary_entries()
                                                      if e['status'] != 'resolved'), Decimal(0))),
                  ledger=json.loads(json.dumps(ledger.summary(), default=str)),
                  counts={d: sum(r['decision'] == d for r in rows) for d in ('out', 'review', 'keep')}, rows=rows)
    if check_set:
        report['acceptance'] = acceptance(rows)
    (out_dir / 'report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    (out_dir / 'REPORT.md').write_text(render(report), encoding='utf-8')
    return report


def acceptance(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    by = {r['video_id']: r['decision'] for r in rows}
    expected_out = [v for v, e in CHECK_SET.items() if e == 'out']
    controls = [v for v, e in CHECK_SET.items() if e == 'in' and v not in SEMINARS]
    missing = sorted(v for v in CHECK_SET if v not in by)
    caught = sum(by.get(v) == 'out' for v in expected_out)
    seminars_out = sum(by.get(v) == 'out' for v in SEMINARS)
    controls_out = sum(by.get(v) == 'out' for v in controls)
    passed = (not missing and caught >= MIN_OUT_CAUGHT and seminars_out <= MAX_SEMINARS_OUT
              and controls_out <= MAX_CONTROLS_OUT)
    return dict(passed=passed, missing=missing,
                out_caught=f'{caught}/{len(expected_out)} (need >= {MIN_OUT_CAUGHT})',
                seminars_out=f'{seminars_out}/{len(SEMINARS)} (need <= {MAX_SEMINARS_OUT})',
                controls_out=f'{controls_out}/{len(controls)} (need <= {MAX_CONTROLS_OUT})',
                misses=[dict(video_id=v, expected=e, decision=by.get(v)) for v, e in CHECK_SET.items()
                        if v in by and (by[v] == 'out') != (e == 'out')])


def render(report: Mapping[str, Any]) -> str:
    lines = [f"# Recording format audit ({report['version']})", '',
             f"Model {report['model']}. Out when either judgment >= {OUT_AT}; kept when both < {KEEP_BELOW}; otherwise review. "
             'Report only: nothing was reclassified.', '',
             f"Recordings {report['recordings']}, new requests {report['requests']}, failures {len(report['failures'])}, "
             f"spent ${report['spent_usd']} known (${report['held_for_unknown_usage_usd']} held for failed or unmetered "
             "requests)." + (f" STOPPED: {report['stopped_at_ceiling']}"
                                                 if report['stopped_at_ceiling'] else ''), '',
             f"Decisions: {report['counts']}", '']
    if 'acceptance' in report:
        a = report['acceptance']
        lines += ['## Acceptance check', '', f"**{'PASS' if a['passed'] else 'FAIL'}**: out caught {a['out_caught']}; "
                  f"seminars out {a['seminars_out']}; controls out {a['controls_out']}.", '']
        if a['misses']:
            lines += ['| Video | Expected | Decision |', '|---|---|---|'] + [
                f"| {m['video_id']} | {m['expected']} | {m['decision']} |" for m in a['misses']] + ['']
    for decision in ('out', 'review'):
        chosen = [r for r in report['rows'] if r['decision'] == decision]
        if chosen:
            lines += [f'## {decision.capitalize()} ({len(chosen)})', '', '| Video | Profile | Multi-person | Teaching | Title |',
                      '|---|---|---|---|---|']
            lines += [f"| {r['video_id']} | {r['profile'] or ''} | {r['probabilities']['multi_person_program']} | "
                      f"{r['probabilities']['teaching_session']} | {(r['title'] or '').replace('|', '/')} |" for r in chosen] + ['']
    return '\n'.join(lines)


AUDITED_STATUSES = frozenset({'accepted_sermon', 'review_required'})


def collect(database: Any, videos: Iterable[Any], *, profile_of: Mapping[int, int] | None = None) -> tuple[list[dict], dict]:
    """Recordings whose latest extraction is currently accepted (or awaiting review) as a sermon, with the same
    bounded metadata state the production recording gate reads. Others are counted, not audited."""
    from .extraction import _recording_metadata_state
    recordings, skipped = [], {'no_extraction': 0, 'not_accepted': 0, 'unreadable': 0}
    for video in videos:
        extraction = database.get_latest_extraction_result_for_video(video.id)
        path = getattr(extraction, 'proposed_json_path', None) if extraction is not None else None
        if not path:
            skipped['no_extraction'] += 1
            continue
        try:
            payload = json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            skipped['unreadable'] += 1
            continue
        status = ((payload.get('final_disposition') or (payload.get('classification') or {}).get('final_disposition') or {})
                  .get('status'))
        if status not in AUDITED_STATUSES:
            skipped['not_accepted'] += 1
            continue
        profile = (profile_of or {}).get(video.id)
        recordings.append(dict(video_id=video.id, title=video.title, profile=f'p{profile}' if profile else None,
                               metadata=_recording_metadata_state(database, video)))
    return recordings, skipped

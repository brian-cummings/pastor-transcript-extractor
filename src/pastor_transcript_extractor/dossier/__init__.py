"""Pastor dossier for an outside reviewer (`pte analysis dossier`; modelled on Brian's Henry Johnson summary).

Two paid stages through `deepinfra_transport`, then free checks and rendering:
1. One summary per sermon, from that sermon's saved block outline and selected text (`sermon_input`), reasoning
   effort low. Cached by request, so reruns and other churches reuse it.
2. One write-up per pastor, from his sermon summaries and code-made measurement tables, reasoning effort high.
3. Code checks: each quote must appear word for word in the text that was sent (failures are dropped and counted);
   every sermon a theme cites must exist; a theme resting on one sermon is marked; ideology labels are flagged.
Fit numbers, distinctive traits and preaching measures come from code (church fit and the pastor report), never from
the model. The write-up describes; it does not decide fit.
"""
from __future__ import annotations

from decimal import Decimal
import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from ..deepinfra_transport import ChatPolicy, DeepInfraFatalError, DeepInfraRequestError, OutputCapReached

VERSION = 'pastor-dossier-v1'
MODEL = 'deepseek-ai/DeepSeek-V4-Pro-0813'
SUMMARY_POLICY = ChatPolicy(model=MODEL, input_usd_per_million='1.30', output_usd_per_million='2.60',
                            output_cap=32768, reasoning_effort='low', timeout_seconds=900.0)
PROFILE_POLICY = ChatPolicy(model=MODEL, input_usd_per_million='1.30', output_usd_per_million='2.60',
                            output_cap=65536, reasoning_effort='high', timeout_seconds=1800.0)
EXPECTED_OUTPUT_TOKENS = {'summary': 15000, 'profile': 30000}   # planning estimate only; the ledger reserves the cap
JSON_FORMAT = {'type': 'json_object'}
IDEOLOGY_LABELS = re.compile(r'\b(liberal|conservative|progressive|fundamentalist|evangelical left|right[- ]wing|'
                             r'left[- ]wing|christian nationalist|woke|traditionalist|modernist)\b', re.I)

SUMMARY_SYSTEM = """You summarize one sermon for a church member reviewing pastoral candidates.
You are given the sermon's metadata, an outline of every part of the sermon (timestamped blocks with the topics,
salvation themes, appeals to listeners, sources and style an earlier analysis found), and the full text of the blocks
that carry its substance. Other blocks appear only in the outline.
Write plainly and fairly. Describe what the preacher argues and urges, in his own terms; do not evaluate him, do not
apply theological or political labels, and do not add anything the material does not support.
Return JSON only:
{"main_point": "one sentence: the sermon's central claim",
 "summary": "90 to 140 words: the passage or theme, how the argument moves, and what he asks listeners to do",
 "key_points": ["up to 4 short points"],
 "quotes": [{"block": <block number>, "text": "an exact passage of 10 to 40 words copied word for word from that block's text"}],
 "uncertain": "anything the material leaves unclear, or an empty string"}
Give one or two quotes. Copy them exactly from the block text, including its wording mistakes."""

PROFILE_SYSTEM = """You write the preaching profile of one pastor for a church member reviewing candidates.
You are given numbered summaries of his sermons and tables measured from the full corpus (his distinctive traits
against about one hundred other preachers, and plain preaching measures). The tables are facts; use them, do not
restate their numbers unless they help.
Rules:
- Every theme in "outlook" must cite the numbers of the sermons it rests on. A theme supported by only one sermon is
  allowed but must say so.
- Describe stances with what he says; never use ideology labels (liberal, conservative, progressive, fundamentalist,
  Christian nationalist and the like).
- If the summaries and a measured trait seem to disagree, say so plainly rather than choosing one.
- Name concrete things an interviewer should check (claims to verify, emphases to ask about).
Return JSON only:
{"overview": "2 short paragraphs: who he comes across as and the idea that ties his preaching together",
 "preaching_style": "1 to 2 paragraphs: how his sermons are built and delivered, strengths and cautions",
 "outlook": [{"theme": "short heading", "text": "2 to 4 sentences", "sermons": [numbers]}],
 "interview_checks": ["specific things to verify or ask"],
 "bottom_line": "1 short paragraph"}"""


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _normalize(text: str) -> str:
    return ' '.join(re.sub(r"[^\w']+", ' ', text.lower()).split())


def verify_quotes(quotes: Sequence[Mapping], excerpts: Sequence[Mapping]) -> tuple[list[dict], list[dict]]:
    """Keep quotes found word for word (case and punctuation aside) in a block whose text was sent."""
    by_block = {e['ordinal']: e for e in excerpts}
    kept, dropped = [], []
    for quote in quotes or []:
        text = str(quote.get('text', '')).strip()
        block = by_block.get(quote.get('block'))
        home = block if block and _normalize(text) and _normalize(text) in _normalize(block['text']) else next(
            (e for e in excerpts if _normalize(text) and _normalize(text) in _normalize(e['text'])), None)
        if home is None or len(text.split()) < 6:
            dropped.append(dict(quote))
        else:
            kept.append(dict(text=text, block=home['ordinal'], start_seconds=home['start_seconds'], clock=home['clock']))
    return kept, dropped


def summary_messages(sermon: Mapping, built: Mapping) -> list[dict]:
    excerpts = '\n\n'.join(f"[block {e['ordinal']} at {e['clock']}]\n{e['text']}" for e in built['excerpts'])
    user = (f"Sermon: {sermon['title']}\nPreacher: {sermon['pastor_name']}\n\nOutline of every block:\n"
            + '\n'.join(built['outline']) + f"\n\nFull text of the marked blocks:\n\n{excerpts}")
    return [dict(role='system', content=SUMMARY_SYSTEM), dict(role='user', content=user)]


def profile_messages(name: str, summaries: Sequence[Mapping], tables: str) -> list[dict]:
    listed = '\n\n'.join(f"Sermon {i}: {s['title']}\nMain point: {s['main_point']}\n{s['summary']}\nKey points: "
                         + '; '.join(s.get('key_points', [])) for i, s in enumerate(summaries, 1))
    user = f"Pastor: {name}\n\nSermon summaries:\n\n{listed}\n\nMeasured from the full corpus:\n{tables}"
    return [dict(role='system', content=PROFILE_SYSTEM), dict(role='user', content=user)]


def parse_json(content: str) -> dict:
    text = content.strip()
    if text.startswith('```'):
        text = text.strip('`').split('\n', 1)[1] if '\n' in text else text
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        raise DeepInfraRequestError('The model returned no JSON object')
    try:
        return json.loads(text[start:end + 1])
    except ValueError as error:
        raise DeepInfraRequestError(f'The model returned invalid JSON: {error}') from error


class Caller:
    """Cached, ledgered calls. `transport_for(policy)` builds the transport (injected in tests)."""

    def __init__(self, cache_root: Path, ledger, transport_for: Callable[[ChatPolicy], Any]):
        self.cache_root, self.ledger, self.transport_for = cache_root, ledger, transport_for
        self.requests, self.failures, self._transports = 0, [], {}
        self._lock = threading.Lock()    # calls run on several threads (deepinfra_workers)

    def key(self, kind: str, policy: ChatPolicy, messages: Sequence[Mapping]) -> str:
        return digest(dict(version=VERSION, kind=kind, model=policy.model, reasoning_effort=policy.reasoning_effort,
                           output_cap=policy.output_cap, messages=list(messages)))

    def cached(self, kind: str, policy: ChatPolicy, messages: Sequence[Mapping]) -> dict | None:
        path = self.cache_root / kind / f'{self.key(kind, policy, messages)}.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

    def call(self, kind: str, policy: ChatPolicy, messages: Sequence[Mapping], label: str) -> dict | None:
        hit = self.cached(kind, policy, messages)
        if hit is not None:
            return hit
        with self._lock:
            entry = f'dossier/{kind}/{label}/{self.ledger.entry_count(f"dossier/{kind}/{label}/")}'
            self.ledger.reserve(entry, 'dossier', policy.worst_case(messages), model=policy.model, kind=kind)
            self.requests += 1
            if policy not in self._transports:
                self._transports[policy] = self.transport_for(policy)
            transport = self._transports[policy]
        try:
            result = transport.chat(messages, response_format=JSON_FORMAT)
        except OutputCapReached as error:
            self._resolve(entry, error.result)
            self._fail(kind, label, error)
            return None
        except DeepInfraFatalError:
            self.ledger.resolve(entry, actual_usd=None, error='fatal')
            raise
        except DeepInfraRequestError as error:
            self.ledger.resolve(entry, actual_usd=None, error=type(error).__name__)
            self._fail(kind, label, error)
            return None
        self._resolve(entry, result)
        try:
            answer = parse_json(result.content)
        except DeepInfraRequestError as error:   # paid for, but unusable: recorded, never retried here
            self._fail(kind, label, error)
            return None
        record = dict(answer=answer, model=result.model, input_tokens=result.input_tokens,
                      output_tokens=result.output_tokens, usd=str(result.usd) if result.usd is not None else None)
        path = self.cache_root / kind / f'{self.key(kind, policy, messages)}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding='utf-8')
        return record

    def _fail(self, kind: str, label: str, error: Exception) -> None:
        with self._lock:
            self.failures.append(dict(kind=kind, label=label, error=str(error)))

    def _resolve(self, entry: str, result) -> None:
        if result.usd is not None:
            self.ledger.resolve(entry, actual_usd=result.usd, input_tokens=result.input_tokens,
                                output_tokens=result.output_tokens)
        else:
            self.ledger.resolve(entry, actual_usd=None, error='usage_missing')


def check_profile(answer: Mapping, sermon_count: int) -> tuple[dict, list[str]]:
    """Sermon citations must exist; single-sermon themes are marked; ideology labels are flagged, not edited."""
    warnings, outlook = [], []
    for theme in answer.get('outlook', []):
        cited = sorted({n for n in theme.get('sermons', []) if isinstance(n, int) and 1 <= n <= sermon_count})
        invalid = [n for n in theme.get('sermons', []) if n not in cited]
        if invalid:
            warnings.append(f"Theme \"{theme.get('theme')}\" cited sermons that do not exist: {invalid}")
        if not cited:
            warnings.append(f"Theme \"{theme.get('theme')}\" cites no sermon and was left out")
            continue
        outlook.append(dict(theme=theme.get('theme', ''), text=theme.get('text', ''), sermons=cited,
                            single_sermon=len(cited) == 1))
    text = json.dumps(answer, ensure_ascii=False)
    labels = sorted({m.group(0).lower() for m in IDEOLOGY_LABELS.finditer(text)})
    if labels:
        warnings.append(f"Ideology label(s) in the write-up despite the rule: {', '.join(labels)}")
    return dict(answer, outlook=outlook), warnings


def expected_usd(policy: ChatPolicy, messages: Sequence[Mapping], kind: str) -> Decimal:
    characters = sum(len(m['content']) for m in messages)
    return policy.cost(int(characters / 3.6), EXPECTED_OUTPUT_TOKENS[kind])

"""What a sermon summary is given: the full text of every saved block, each headed by what the saved analysis found in
it (topics, salvation leaves, listener asks, sources used, public life and style).

The blocks and signals are the ones the benchmark explainer scored (`<out>/signals/v<id>.json`), so the summary reads
the sermon through the same analysis the measurements came from.

History: the first rule (2026-11-26, input `selected-text-v1`) sent text only for salvation, ask and public-life blocks,
each topic's strongest block and the ends (34% of Henry Johnson's words). Its calibration passed 16 of 17, but the one
miss came from that selection (Matthew 21's exposition of the entry was never sent), and the saving was about $0.01 per
sermon. Brian chose to try the full text with the labels as headers (`full-text-v2`).
"""
from __future__ import annotations

from typing import Mapping

from ..benchmark_explainer import render, values

INPUT_VERSION = 'full-text-v2'
HEADER_TOPICS = 3


def _clock(seconds: float) -> str:
    seconds = int(seconds or 0)
    return f'{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}' if seconds >= 3600 else f'{seconds // 60}:{seconds % 60:02d}'


def _strong(block: Mapping, family: str) -> list[str]:
    return sorted((n for n, v in block['signals'].items() if n[0] == family and v >= values.floor_for(n)),
                  key=lambda n: -block['signals'][n])


def labels(block: Mapping) -> str:
    parts = []
    topics = _strong(block, 'T')[:HEADER_TOPICS]
    if topics:
        parts.append('topics: ' + ', '.join(render.label(n).split(': ', 1)[1] for n in topics))
    for family in ('S', 'L', 'M', 'P', 'H'):
        names = _strong(block, family)
        if names:
            parts.append(f"{render.FAMILY.get(family, family).lower()}: "
                         + ', '.join(n.split(':', 1)[1].replace('_', ' ') for n in names))
    return '; '.join(parts) or 'no strong signal'


def build(signals: Mapping) -> dict:
    """{'version', 'excerpts': [{'ordinal', 'start_seconds', 'clock', 'labels', 'text'}], 'stats': {...}}."""
    blocks = sorted(signals['blocks'], key=lambda b: b['ordinal'])
    excerpts = [dict(ordinal=b['ordinal'], start_seconds=b['start_seconds'], clock=_clock(b['start_seconds']),
                     labels=labels(b), text=' '.join(b['text'].split())) for b in blocks]
    words = sum(len(e['text'].split()) for e in excerpts)
    return dict(version=INPUT_VERSION, excerpts=excerpts,
                stats=dict(blocks=len(blocks), text_blocks=len(blocks), words=words, words_sent=words))

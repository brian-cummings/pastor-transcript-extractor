"""What a sermon summary is given: an outline of every saved block, plus full text only where the saved analysis says
the sermon's substance is (rules fixed 2026-11-26, before any summary was generated).

The blocks and their signals are the ones the benchmark explainer scored (`<out>/signals/v<id>.json`): topics (T),
salvation leaves (S), listener asks (L), sources used (M), public life (P) and style (H). Reusing them keeps the summary
on the same analysis the measurements came from and sends about a third of the words.

Full text is sent for:
1. every block with a salvation, ask or public-life signal at or above its floor;
2. for each topic at or above its floor anywhere in the sermon, the block where it is strongest, so exposition with no
   leaf signal is still read;
3. the first and last block (the introduction and the appeal).
Every other block appears in the outline only, with its topics, leaves, asks, sources and style. On Henry Johnson's 35
sermons this sends 35% of the words (a first rule that also sent source blocks and one block per topic run sent 75%).
"""
from __future__ import annotations

from typing import Mapping, Sequence

from ..benchmark_explainer import render, values

TEXT_FAMILIES = ('S', 'L', 'P')
OUTLINE_TOPICS = 3


def _clock(seconds: float) -> str:
    seconds = int(seconds or 0)
    return f'{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}' if seconds >= 3600 else f'{seconds // 60}:{seconds % 60:02d}'


def _strong(block: Mapping, families: Sequence[str]) -> list[str]:
    return sorted((name for name, value in block['signals'].items()
                   if name[0] in families and value >= values.floor_for(name)),
                  key=lambda name: -block['signals'][name])


def _top_topics(block: Mapping) -> list[str]:
    topics = sorted(((v, n) for n, v in block['signals'].items() if n.startswith('T:') and v >= values.floor_for(n)),
                    reverse=True)
    return [n for _, n in topics[:OUTLINE_TOPICS]]


def selected_ordinals(blocks: Sequence[Mapping]) -> set[int]:
    chosen = {b['ordinal'] for b in blocks if _strong(b, TEXT_FAMILIES)}
    strongest: dict[str, tuple[float, int]] = {}
    for block in blocks:
        for name, value in block['signals'].items():
            if name.startswith('T:') and value >= values.floor_for(name) and value > strongest.get(name, (-1.0, 0))[0]:
                strongest[name] = (value, block['ordinal'])
    chosen |= {ordinal for _, ordinal in strongest.values()}
    if blocks:
        chosen |= {blocks[0]['ordinal'], blocks[-1]['ordinal']}
    return chosen


def build(signals: Mapping) -> dict:
    """{'outline': [lines], 'excerpts': [{'ordinal', 'start_seconds', 'clock', 'text'}], 'stats': {...}}."""
    blocks = sorted(signals['blocks'], key=lambda b: b['ordinal'])
    chosen = selected_ordinals(blocks)
    outline, excerpts = [], []
    for block in blocks:
        parts = []
        topics = _top_topics(block)
        if topics:
            parts.append('topics: ' + ', '.join(render.label(n).split(': ', 1)[1] for n in topics))
        for family in ('S', 'L', 'M', 'P', 'H'):
            names = _strong(block, family)
            if names:
                parts.append(f"{render.FAMILY.get(family, family).lower()}: " + ', '.join(n.split(':', 1)[1].replace('_', ' ') for n in names))
        mark = ' [text below]' if block['ordinal'] in chosen else ''
        outline.append(f"[{_clock(block['start_seconds'])}] block {block['ordinal']}: {'; '.join(parts) or 'no strong signal'}{mark}")
        if block['ordinal'] in chosen:
            excerpts.append(dict(ordinal=block['ordinal'], start_seconds=block['start_seconds'],
                                 clock=_clock(block['start_seconds']), text=' '.join(block['text'].split())))
    total = sum(len(b['text'].split()) for b in blocks)
    sent = sum(len(e['text'].split()) for e in excerpts)
    return dict(outline=outline, excerpts=excerpts,
                stats=dict(blocks=len(blocks), text_blocks=len(excerpts), words=total, words_sent=sent))

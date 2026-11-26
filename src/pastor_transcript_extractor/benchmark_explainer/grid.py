"""Fixed scoring grid (spec section 18.1, Brian 2026-11-26): a sermon's explainer blocks stay the blocks it was first
scored on; the sermon window chooses among them.

- Local-LLM classifications are read as before: the final-pass blocks labelled `sermon`.
- Jev classifications: the grid is the sermon's frozen grid (`<out>/grids/v<id>.json`, written by `refresh` from the
  classification it replaces) or, when there is none, the current classification's final pass. A grid block whose
  segments all lie inside the window is kept unchanged, so its saved Jev answers stay cache hits. An edge block is cut
  to the segments whose midpoint lies inside the window, and its text is rebuilt by the rule that reproduces the
  block's saved text exactly (the builders differ: per-block caption normalization, recording-wide caption units, or
  plain lines). If no rule reproduces it, the whole block is kept when its midpoint is inside the window and dropped
  otherwise. Stretches of the window the frozen grid does not cover take the current classification's blocks there.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from ..bound_claims.common import read_json, write_json
from ..caption_normalization import normalize_caption_fragments
from ..thought_units import public_set

GRID_DIR = 'grids'
COVERAGE_GAP_SECONDS = 30.0    # grid blocks closer than this count as one covered stretch
CURRENT_ID_OFFSET = 100_000    # ids for blocks taken from the current classification beside a frozen grid
_FIELDS = ('block_id', 'start_seconds', 'end_seconds', 'text', 'segment_indexes')


def is_jev(payload: Mapping[str, Any]) -> bool:
    return str((payload.get('classification') or {}).get('model') or '').startswith('jev')


def final_pass(payload: Mapping[str, Any]) -> list[dict]:
    blocks = payload['classification']['blocks']
    return [{k: b[k] for k in _FIELDS} for b in blocks[public_set.final_pass_start(blocks):] if b['text'].strip()]


def grid_path(out: Path, video_id: int) -> Path:
    return out / GRID_DIR / f'v{video_id}.json'


def freeze(out: Path, video_id: int, payload: Mapping[str, Any], source: str) -> bool:
    """Write the sermon's grid once, from the classification it was scored on; an existing grid is never replaced."""
    path = grid_path(out, video_id)
    if path.exists():
        return False
    classification = payload.get('classification') or {}
    write_json(path, dict(video_id=video_id, source=source, model=classification.get('model'),
                          block_builder_version=classification.get('block_builder_version'), blocks=final_pass(payload)))
    return True


def frozen_grid(out: Path, video_id: int) -> dict | None:
    """The sermon's frozen grid: its grid file, else the classification archived by its earliest refresh run."""
    path = grid_path(out, video_id)
    if path.exists():
        return read_json(path)
    archives = sorted((out / 'refresh').glob(f'*/archive/v{video_id}/archived.json'), key=lambda f: f.stat().st_mtime)
    if not archives:
        return None
    archived = read_json(archives[0].parent / 'proposed.json')
    return dict(video_id=video_id, source=f'refresh archive {archives[0].parents[2].name}', blocks=final_pass(archived))


def _timed(segments: Sequence[Mapping[str, Any]]) -> dict[int, Mapping[str, Any]]:
    return {i: g for i, g in enumerate(segments) if g.get('start_seconds') is not None and g.get('end_seconds') is not None
            and g['end_seconds'] > g['start_seconds']}


class _Text:
    """The three ways saved blocks were given text, each computed only when asked."""

    def __init__(self, segments: Sequence[Mapping[str, Any]]):
        self.segments, self._units = segments, None

    def units(self):
        if self._units is None:
            timed = _timed(self.segments)
            normalized = normalize_caption_fragments((i, g['text']) for i, g in timed.items())
            self._units = [([i for i in u.source_segment_indexes if i in timed], u.text) for u in normalized.units]
        return self._units

    def build(self, method: str, indexes: Sequence[int]) -> str:
        if method == 'block_normalized':
            return normalize_caption_fragments((i, self.segments[i]['text']) for i in indexes).text
        if method == 'lines':
            return '\n'.join(self.segments[i]['text'] for i in indexes)
        chosen = set(indexes)
        return '\n'.join(text for source, text in self.units() if source and set(source) <= chosen)

    def method_for(self, block: Mapping[str, Any]) -> str | None:
        for method in ('block_normalized', 'recording_units', 'lines'):
            if self.build(method, block['segment_indexes']) == block['text']:
                return method
        return None


def _inside(segment: Mapping[str, Any], start: float, end: float) -> bool:
    if segment.get('start_seconds') is None or segment.get('end_seconds') is None:
        return False
    return start <= (segment['start_seconds'] + segment['end_seconds']) / 2 <= end


def select(blocks: Sequence[Mapping[str, Any]], start: float, end: float, segments: Sequence[Mapping[str, Any]],
           text: _Text, diagnostics: dict, id_offset: int = 0) -> list[dict]:
    chosen = []
    for block in blocks:
        if block['end_seconds'] <= start or block['start_seconds'] >= end:
            continue
        kept = [i for i in block['segment_indexes'] if _inside(segments[i], start, end)]
        if not kept:
            continue
        if kept == list(block['segment_indexes']):
            chosen.append(dict(block, block_id=block['block_id'] + id_offset))
            diagnostics['kept'] += 1
            continue
        method = text.method_for(block)
        if method is None:
            diagnostics['edge_fallback'] += 1
            if start <= (block['start_seconds'] + block['end_seconds']) / 2 <= end:
                chosen.append(dict(block, block_id=block['block_id'] + id_offset))
            continue
        cut = text.build(method, kept)
        if not cut.strip():
            continue
        times = [segments[i] for i in kept]
        chosen.append(dict(block_id=block['block_id'] + id_offset, segment_indexes=kept, text=cut,
                           start_seconds=min(float(g['start_seconds']) for g in times),
                           end_seconds=max(float(g['end_seconds']) for g in times)))
        diagnostics['edge_cut'] += 1
    return chosen


def _covered(blocks: Sequence[Mapping[str, Any]]) -> list[tuple[float, float]]:
    spans: list[list[float]] = []
    for block in sorted(blocks, key=lambda b: b['start_seconds']):
        if spans and block['start_seconds'] - spans[-1][1] <= COVERAGE_GAP_SECONDS:
            spans[-1][1] = max(spans[-1][1], block['end_seconds'])
        else:
            spans.append([block['start_seconds'], block['end_seconds']])
    return [(a, b) for a, b in spans]


def _uncovered(start: float, end: float, covered: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    pieces, cursor = [], start
    for a, b in covered:
        if b <= cursor or a >= end:
            continue
        if a > cursor:
            pieces.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < end:
        pieces.append((cursor, end))
    return pieces


def scoring_blocks(out: Path, sermon: Mapping[str, Any], payload: Mapping[str, Any] | None = None) -> tuple[list[dict], dict]:
    """The explainer's blocks for one sermon, in time order, and how they were chosen."""
    payload = payload if payload is not None else read_json(Path(sermon['extraction_path']))
    if not is_jev(payload):
        return public_set.sermon_blocks(payload), dict(rule='local_llm_labels')
    window = payload.get('sermon_window') or {}
    start, end = window.get('start_seconds'), window.get('end_seconds')
    frozen = frozen_grid(out, sermon['video_id'])
    diagnostics = dict(rule='frozen_grid_window' if frozen else 'current_grid_window', kept=0, edge_cut=0,
                       edge_fallback=0, from_current=0)
    if start is None or end is None or end <= start:
        return [], diagnostics
    segments, text = payload['segments'], _Text(payload['segments'])
    grid = frozen['blocks'] if frozen else final_pass(payload)
    chosen = select(grid, float(start), float(end), segments, text, diagnostics)
    if frozen:
        current = final_pass(payload)
        before = len(chosen)
        for a, b in _uncovered(float(start), float(end), _covered(grid)):
            chosen += select(current, a, b, segments, _Text(segments), dict(kept=0, edge_cut=0, edge_fallback=0),
                             id_offset=CURRENT_ID_OFFSET)
        diagnostics['from_current'] = len(chosen) - before
    chosen.sort(key=lambda b: (b['start_seconds'], b['block_id']))
    ids = [b['block_id'] for b in chosen]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Scoring blocks for v{sermon['video_id']} repeat a block id")
    return chosen, diagnostics

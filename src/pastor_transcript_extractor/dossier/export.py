"""`pte analysis dossier-export`: copy the latest dossier run's reader-facing DOSSIER.md files into a folder of the
reader's choosing under descriptive names (for uploading to a shared drive). Free; reads saved files only.

The set is the one the latest run listed in INDEX.md, in rank order. INTERNAL_NOTES.md and JSON stay behind.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from ..bound_claims.common import ensure_outside_repository, read_json

LINK = re.compile(r'\]\((profile-\d+)/DOSSIER\.md\)')


def _safe(text: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'[\\/:*?"<>|]', '-', text)).strip()


def file_name(position: int, name: str, rank: int, church: str) -> str:
    person = re.sub(r'\s*\(profile \d+\)$', '', name)
    return _safe(f'{position:02d} {person} - {church} dossier.md')   # the number gives the order; a rank here misled


def export(dossier_root: Path, concerns: dict, output: Path) -> list[Path]:
    folder = dossier_root / concerns['version']
    index = folder / 'INDEX.md'
    if not index.exists():
        raise ValueError(f'No dossier run for {concerns["version"]} yet ({index}): run `pte analysis dossier` first')
    profiles = LINK.findall(index.read_text(encoding='utf-8'))
    if not profiles:
        raise ValueError(f'{index} lists no dossiers')
    output = ensure_outside_repository(output)
    output.mkdir(parents=True, exist_ok=True)
    written = []
    for position, profile in enumerate(profiles, 1):
        record = read_json(folder / profile / 'dossier.json')
        if record.get('concerns') != concerns['version']:
            raise ValueError(f"{profile} was written for {record.get('concerns')}, not {concerns['version']}")
        target = output / file_name(position, record['name'], record['fit']['rank'], concerns['church'])
        shutil.copyfile(folder / profile / 'DOSSIER.md', target)
        written.append(target)
    return written

"""`pte analysis dossier-export`: copy the latest dossier run's reader-facing DOSSIER.md files into a folder of the
reader's choosing under descriptive names (for uploading to a shared drive). Free; reads saved files only.

The set is the one the latest run listed in INDEX.md; file names carry no number, so they stay stable across runs. INTERNAL_NOTES.md and JSON stay behind.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from ..benchmark_explainer.data import display_pastor_name
from ..bound_claims.common import ensure_outside_repository, read_json

LINK = re.compile(r'\]\((profile-\d+)/DOSSIER\.md\)')


def _safe(text: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'[\\/:*?"<>|]', '-', text)).strip()


def file_name(name: str, church: str) -> str:
    person = re.sub(r'\s*\(profile \d+\)$', '', display_pastor_name(name))
    return _safe(f'{person} - {church} dossier.md')   # no number: order and rank shift run to run, the name doesn't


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
    for profile in profiles:
        record = read_json(folder / profile / 'dossier.json')
        if record.get('concerns') != concerns['version']:
            raise ValueError(f"{profile} was written for {record.get('concerns')}, not {concerns['version']}")
        target = output / file_name(record['name'], concerns['church'])
        for old in output.iterdir():   # a case-insensitive disk would keep an old "DANNY WELLS ..." spelling
            if old.name != target.name and old.name.lower() == target.name.lower():
                old.unlink()
        shutil.copyfile(folder / profile / 'DOSSIER.md', target)
        written.append(target)
    return written

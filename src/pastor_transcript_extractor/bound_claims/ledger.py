"""One durable pilot ledger: ceiling, reservations and attempt counting for steps B, D and E.

A request reserves its worst case before dispatch. When provider usage is
known the reservation is replaced by known list-price usage; unresolved usage
keeps its full reservation forever. Cache hits never reach the ledger.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import fcntl
import json
import os
from pathlib import Path
import threading
from typing import Any

from .common import read_json, write_json

VERSION = 'bound-claim-pilot-ledger-v1'
CEILING_USD = Decimal('10.00')
CEILING_ATTEMPTS = 1200
STEPS = ('leaf', 'extract_pro', 'extract_flash', 'verify', 'recording_gate_audit', 'dossier', 'reclassify')
CENT = Decimal('0.000000001')


def list_price_usd(input_tokens: int, output_tokens: int, input_per_million: str, output_per_million: str) -> Decimal:
    return (Decimal(input_tokens) * Decimal(input_per_million) + Decimal(output_tokens) * Decimal(output_per_million)) / Decimal(1_000_000)


class CeilingExceeded(ValueError):
    pass


class PilotLedger:
    """`journal=True` (opt-in, one process): state is kept in memory, each reserve or resolve appends one line to
    `<ledger>.journal.jsonl`, and `checkpoint()` writes the full ledger and clears the journal. Reading replays the
    journal, so an interrupted run still counts every reservation. The ceiling checks are the same in both modes."""

    def __init__(self, path: Path, *, ceiling_usd: Decimal = CEILING_USD, ceiling_attempts: int = CEILING_ATTEMPTS,
                 journal: bool = False):
        self.path = Path(path)
        self.ceiling_usd = Decimal(ceiling_usd)
        self.ceiling_attempts = ceiling_attempts
        self.journal = journal
        self._journal_path = self.path.with_name(self.path.name + '.journal.jsonl')
        if journal:
            self._thread_lock = threading.RLock()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._owner = self.path.with_name(self.path.name + '.owner').open('a')
            try:
                fcntl.flock(self._owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError(f'{self.path} is in use by another run') from error
            self._state = self._load()
            self._total = self._committed(self._state)
            self._prefixes: dict[str, int] = {}
            for key in self._state['entries']:
                self._count_prefix(key)
        elif self._journal_path.exists():
            raise ValueError(f'{self.path} has an unsaved journal; open it with journal=True')

    def _load(self) -> dict[str, Any]:
        ledger = self._read_file()
        if self._journal_path.exists():
            for line in self._journal_path.read_text().splitlines():
                if line.strip():
                    record = json.loads(line)
                    ledger['entries'][record['id']] = record['entry']
        return ledger

    def _count_prefix(self, key: str) -> None:
        prefix = key.rsplit('/', 1)[0] + '/'
        self._prefixes[prefix] = self._prefixes.get(prefix, 0) + 1

    def _append(self, entry_id: str, entry: dict[str, Any]) -> None:
        with self._journal_path.open('a') as handle:
            handle.write(json.dumps(dict(id=entry_id, entry=entry), sort_keys=True) + '\n')
            handle.flush()

    def close(self) -> None:
        """Journal mode: release the one-process lock (the journal stays until the next checkpoint)."""
        if self.journal and not self._owner.closed:
            fcntl.flock(self._owner, fcntl.LOCK_UN)
            self._owner.close()

    def checkpoint(self) -> None:
        """Journal mode: write the full ledger, then clear the journal (replay is idempotent if interrupted between)."""
        if not self.journal:
            return
        with self._thread_lock:
            write_json(self.path, self._state)
            self._journal_path.unlink(missing_ok=True)

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_name(self.path.name + '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def _read(self) -> dict[str, Any]:
        if self.journal:
            return self._state
        return self._read_file()

    def _read_file(self) -> dict[str, Any]:
        if not self.path.exists():
            return dict(version=VERSION, ceiling_usd=str(self.ceiling_usd), ceiling_attempts=self.ceiling_attempts, entries={})
        ledger = read_json(self.path)
        if (ledger.get('version') != VERSION or Decimal(ledger['ceiling_usd']) != self.ceiling_usd
                or ledger['ceiling_attempts'] != self.ceiling_attempts):
            raise ValueError('Ledger ceiling or version differs from the frozen pilot')
        return ledger

    @staticmethod
    def _committed(ledger: dict[str, Any]) -> Decimal:
        total = Decimal(0)
        for entry in ledger['entries'].values():
            total += Decimal(entry['actual_usd'] if entry['status'] == 'resolved' else entry['reserved_usd'])
        return total

    def committed_usd(self) -> Decimal:
        if self.journal:
            with self._thread_lock:
                return self._total
        return self._committed(self._read())

    def attempt_count(self) -> int:
        return len(self._read()['entries'])

    def entry_status(self, entry_id: str) -> str | None:
        entry = self._read()['entries'].get(entry_id)
        return None if entry is None else entry['status']

    def entry_count(self, prefix: str) -> int:
        if self.journal and prefix.endswith('/'):
            with self._thread_lock:
                return sum(n for p, n in self._prefixes.items() if p.startswith(prefix))
        return sum(key.startswith(prefix) for key in self._read()['entries'])

    def remaining(self) -> tuple[Decimal, int]:
        ledger = self._read()
        return self.ceiling_usd - self._committed(ledger), self.ceiling_attempts - len(ledger['entries'])

    def require_step(self, step: str, worst_usd: Decimal, worst_attempts: int) -> None:
        """A step refuses to start when its whole worst case cannot fit the remaining ceiling."""
        remaining_usd, remaining_attempts = self.remaining()
        if worst_usd > remaining_usd or worst_attempts > remaining_attempts:
            raise CeilingExceeded(
                f'{step} worst case ${worst_usd} / {worst_attempts} attempts exceeds remaining '
                f'${remaining_usd} / {remaining_attempts} attempts of the ${self.ceiling_usd} / {self.ceiling_attempts} pilot ceiling')

    def reserve(self, entry_id: str, step: str, reserved_usd: Decimal, **detail: Any) -> None:
        if step not in STEPS:
            raise ValueError('Unknown pilot step')
        if self.journal:
            with self._thread_lock:
                if entry_id in self._state['entries']:
                    raise ValueError('Attempt already reserved; a lost or repeated request is never retried: ' + entry_id)
                if (self._total + reserved_usd > self.ceiling_usd
                        or len(self._state['entries']) + 1 > self.ceiling_attempts):
                    raise CeilingExceeded('Reservation would exceed the pilot ceiling')
                entry = dict(step=step, status='reserved', reserved_usd=str(reserved_usd),
                             reserved_at=datetime.now(timezone.utc).isoformat(), **detail)
                self._append(entry_id, entry)
                self._state['entries'][entry_id] = entry
                self._total += reserved_usd
                self._count_prefix(entry_id)
            return
        with self._locked():
            ledger = self._read()
            if entry_id in ledger['entries']:
                raise ValueError('Attempt already reserved; a lost or repeated request is never retried: ' + entry_id)
            if (self._committed(ledger) + reserved_usd > self.ceiling_usd
                    or len(ledger['entries']) + 1 > self.ceiling_attempts):
                raise CeilingExceeded('Reservation would exceed the pilot ceiling')
            ledger['entries'][entry_id] = dict(step=step, status='reserved', reserved_usd=str(reserved_usd),
                reserved_at=datetime.now(timezone.utc).isoformat(), **detail)
            write_json(self.path, ledger)

    def resolve(self, entry_id: str, *, actual_usd: Decimal | None, input_tokens: int | None = None,
                output_tokens: int | None = None, **detail: Any) -> None:
        """Known usage replaces the reservation; unknown usage keeps it."""
        if self.journal:
            with self._thread_lock:
                entry = dict(self._state['entries'][entry_id])
                self._resolved(entry, actual_usd, input_tokens, output_tokens, detail)
                self._append(entry_id, entry)
                self._state['entries'][entry_id] = entry
                if entry['status'] == 'resolved':
                    self._total += Decimal(entry['actual_usd']) - Decimal(entry['reserved_usd'])
            return
        with self._locked():
            ledger = self._read()
            self._resolved(ledger['entries'][entry_id], actual_usd, input_tokens, output_tokens, detail)
            write_json(self.path, ledger)

    @staticmethod
    def _resolved(entry, actual_usd, input_tokens, output_tokens, detail) -> None:
        if entry['status'] != 'reserved':
            raise ValueError('Attempt already resolved')
        if actual_usd is not None and actual_usd > Decimal(entry['reserved_usd']):
            raise ValueError('Known usage exceeds its reservation; ledger kept at the reservation')
        if actual_usd is None:
            entry.update(status='usage_unknown', **detail)
        else:
            entry.update(status='resolved', actual_usd=str(actual_usd.quantize(CENT)), input_tokens=input_tokens,
                         output_tokens=output_tokens, resolved_at=datetime.now(timezone.utc).isoformat(), **detail)

    def adopt_ceiling(self) -> dict[str, Any]:
        """Replace the stored ceiling with this instance's; entries are untouched and the previous ceiling is returned."""
        if self.journal:
            raise ValueError('Not available on a journal ledger')
        with self._locked():
            ledger = read_json(self.path)
            if ledger.get('version') != VERSION:
                raise ValueError('Ledger version differs from the frozen pilot')
            previous = dict(usd=ledger['ceiling_usd'], attempts=ledger['ceiling_attempts'])
            ledger.update(ceiling_usd=str(self.ceiling_usd), ceiling_attempts=self.ceiling_attempts)
            write_json(self.path, ledger)
        return previous

    def supersede(self, steps: tuple[str, ...], tag: str) -> tuple[list[str], dict[str, Any]]:
        """Move finished attempts of `steps` under a superseded key; their spend and attempts still count toward the ceiling.

        The ledger adopts this instance's ceiling; the previous one is returned so the change is recorded, never silent.
        """
        if self.journal:
            raise ValueError('Not available on a journal ledger')
        with self._locked():
            ledger = read_json(self.path)
            if ledger.get('version') != VERSION:
                raise ValueError('Ledger version differs from the frozen pilot')
            previous = dict(usd=ledger['ceiling_usd'], attempts=ledger['ceiling_attempts'])
            ledger.update(ceiling_usd=str(self.ceiling_usd), ceiling_attempts=self.ceiling_attempts)
            moved = [key for key, entry in ledger['entries'].items() if entry['step'] in steps]
            for key in moved:
                entry = ledger['entries'].pop(key)
                entry.update(superseded_step=entry['step'], step='superseded_' + entry['step'])
                ledger['entries'][f'superseded/{tag}/{key}'] = entry
            write_json(self.path, ledger)
        return moved, previous

    def summary_entries(self) -> list[dict[str, Any]]:
        """Every entry as recorded (status, reserved_usd, actual_usd, ...)."""
        return [dict(entry) for entry in self._read()['entries'].values()]

    def summary(self) -> dict[str, Any]:
        ledger = self._read()
        steps: dict[str, dict[str, Any]] = {}
        for entry in ledger['entries'].values():
            row = steps.setdefault(entry['step'], dict(attempts=0, known_usd=Decimal(0), reserved_unresolved_usd=Decimal(0),
                                                       unresolved=0, input_tokens=0, output_tokens=0))
            row['attempts'] += 1
            if entry['status'] == 'resolved':
                row['known_usd'] += Decimal(entry['actual_usd'])
                row['input_tokens'] += entry.get('input_tokens') or 0
                row['output_tokens'] += entry.get('output_tokens') or 0
            else:
                row['unresolved'] += 1
                row['reserved_unresolved_usd'] += Decimal(entry['reserved_usd'])
        for row in steps.values():
            row['known_usd'] = str(row['known_usd'])
            row['reserved_unresolved_usd'] = str(row['reserved_unresolved_usd'])
        return dict(ceiling_usd=str(self.ceiling_usd), ceiling_attempts=self.ceiling_attempts,
                    attempts=len(ledger['entries']), committed_usd=str(self._committed(ledger)), steps=steps)

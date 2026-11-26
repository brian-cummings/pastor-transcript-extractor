"""Benchmark explainer (docs/BENCHMARK_EXPLAINER.md): what makes a benchmark pastor distinctive, and who else shares it."""

EXPERIMENT = 'benchmark-explainer-v1'
# Target pastors whose recordings come from channel targeting (`video_target_contexts`), not voice-attributed
# profiles. 5 (Brian, 2026-11-26): Jason Vyhmeister, Apison; unprofiled, so the pool never had him. Benchmarks are
# ranked in church fit but are not part of the pool's scaling, so adding one moves no one else's scores.
BENCHMARK_PASTORS = {65: 'Ty Gibson', 66: 'David Asscherick', 5: 'Jason Vyhmeister'}

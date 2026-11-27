"""Reader-facing numbers for the dossier: plain labels, ranks among the other preachers, five fixed bands and a
10-cell text bar. Deterministic presentation of numbers the church-fit reading and the explainer already compute; it
changes no score, weight, floor or ranking. Text only (block characters and emoji), so it survives Google Drive's
plain-text preview and its Markdown import into Google Docs."""
from __future__ import annotations

import statistics
from typing import Mapping, Sequence

from ..benchmark_explainer import free, render as explainer_render

BAR_CELLS = 10
FILLED, EMPTY = '█', '─'
# (lowest place that earns the band, words for a church want, colour, words for a neutral trait)
BANDS = ((0.90, 'Among the strongest', '🟩', 'Much higher than most'),
         (0.75, 'Strong', '🟢', 'Higher than most'),
         (0.25, 'Typical', '⬜', 'About typical'),
         (0.10, 'Weak', '🟧', 'Lower than most'),
         (0.00, 'Among the weakest', '🟥', 'Much lower than most'))

PLAIN = {
    'H:exegetical_exposition': 'Explaining the Bible text', 'H:doctrinal_argument': 'Reasoning through doctrine',
    'H:narrative_illustration': 'Stories and illustrations', 'H:practical_application': 'Practical application',
    'T:adventist_doctrine_identity': 'Adventist beliefs and identity', 'T:church_worship_community': 'Church, worship and community',
    'T:compassion_generosity_service': 'Compassion, generosity and service', 'T:creation_origins_created_order': 'Creation and origins',
    'T:discipleship_spiritual_formation': 'Discipleship and spiritual growth', 'T:eschatology_prophecy': 'Prophecy and the end times',
    'T:ethics_moral_conduct': 'Ethics and moral conduct', 'T:god_character_action': "God's character and actions",
    'T:holy_spirit_person_work': 'The Holy Spirit', 'T:human_nature_identity': 'Human nature and identity',
    'T:jesus_person_work': 'Jesus: who he is and what he did', 'T:mission_evangelism_witness': 'Mission and evangelism',
    'T:relationships_family_interpersonal': 'Relationships and family', 'T:salvation_gospel': 'Salvation and the gospel',
    'T:scripture_revelation': 'The Bible and revelation', 'T:sin_fallenness_human_need': 'Sin and human need',
    'T:society_public_life': 'Society and public life', 'T:spiritual_conflict_unseen_realm': 'Spiritual warfare and the unseen realm',
    'T:suffering_adversity_death': 'Suffering, hardship and death', 'T:vocation_stewardship_daily_life': 'Work, stewardship and daily life',
    'L:change_behavior': 'Asks listeners to change a specific habit or behavior', 'L:civic_action': 'Asks listeners to take civic or political action',
    'L:give': 'Asks listeners to give money or goods', 'L:participate': 'Asks listeners to take part in church life',
    'L:repent': 'Asks listeners to repent or confess', 'L:serve': 'Asks listeners to help people in need',
    'L:spiritual_practice': 'Asks listeners to pray, study or fast', 'L:trust': 'Asks listeners to trust God',
    'L:witness': 'Asks listeners to share their faith',
    'M:biblical_narrative': 'Retells Bible stories', 'M:denominational_source': 'Quotes Adventist sources (e.g. Ellen White)',
    'M:historical_example': 'Uses historical examples', 'M:personal_testimony': 'Tells his own faith experiences',
    'M:quotation': 'Quotes other speakers or writers', 'M:reported_testimony': "Tells other people's faith experiences",
    'S:assurance_security': 'Assurance of salvation', 'S:atonement_as_basis': "Christ's death as the basis of salvation",
    'S:conversion_new_birth': 'Conversion and new birth', 'S:divine_grace_initiative': "Salvation as God's free gift",
    'S:faith_as_receiving_response': 'Faith as how salvation is received', 'S:forgiveness_pardon': 'Forgiveness',
    'S:judgment_final_destiny': 'Judgment and final destiny', 'S:justification_right_standing': 'Being made right with God (justification)',
    'S:obedience_as_condition_or_means': 'Obedience as a condition of salvation',
    'S:obedience_as_consequence_or_evidence': 'Obedience as the fruit of salvation',
    'S:repentance_as_receiving_response': 'Repentance as response to God', 'S:sanctification_transformation': 'Transformation and growth in holiness',
    'P:advocative': 'Urges action on public issues', 'P:critical': 'Criticizes public figures or policies',
    'P:descriptive': 'Describes public events', 'P:illustrative': 'Uses public events as illustrations',
    'P:moral': 'Judges public life morally', 'P:prescriptive': 'Says what government or society should do',
    'P:supportive': 'Endorses public figures or policies', 'P:theological': 'Interprets public events theologically',
    'F:sermon_minutes': 'Sermon length', 'F:scripture_references_per_1000_words': 'Bible references (per 1,000 words)',
    'F:scripture_text_engagement': 'Bible text read aloud (share of words)',
}


def label(name: str) -> str:
    return PLAIN.get(name) or explainer_render.label(name)


def value_text(name: str, value: float | None) -> str:
    if value is None:
        return 'n/a'
    if name == 'F:sermon_minutes':
        return f'{value:.0f} min'
    if name == 'F:scripture_text_engagement':
        return f'{value:.1%}'
    if name in free.DIMENSIONS:
        return f'{value:.1f}'
    return f'{value:.0%} of passages'


def place(value: float | None, others: Sequence[float | None]) -> dict | None:
    """Where `value` falls among the others: how many are strictly lower and higher, and a mid-rank place in 0..1
    (ties count half, so a pastor tied with most of the pool at zero is not 'among the weakest')."""
    others = [o for o in others if o is not None]
    if value is None or not others:
        return None
    lower = sum(1 for o in others if o < value)
    higher = sum(1 for o in others if o > value)
    return dict(lower=lower, higher=higher, others=len(others),
                place=(lower + (len(others) - lower - higher) / 2) / len(others))


def band(spot: Mapping) -> tuple[str, str, str]:
    for floor, want, colour, neutral in BANDS:
        if spot['place'] >= floor:
            return want, colour, neutral
    return BANDS[-1][1:]


def bar(spot: Mapping) -> str:
    filled = round(spot['place'] * BAR_CELLS)
    return cells(filled)


def cells(filled: int) -> str:
    """The whole bar in one code span: Google Docs draws it in one fixed-width green font, so every bar is the same
    length with no gaps; filled cells solid, empty cells a thin line. (Mixing code and plain text came out uneven.)"""
    return f'`{FILLED * filled}{EMPTY * (BAR_CELLS - filled)}`'


def percent(spot: Mapping) -> int:
    """The share of the other preachers he is strictly higher than, as a whole percent."""
    return round(100 * spot['lower'] / spot['others'])


def rank_words(spot: Mapping) -> str:
    """'higher than 77% of preachers'; the ends are said plainly rather than as 100% or 0%."""
    if spot['lower'] == spot['others']:
        return 'the highest of all preachers'
    if spot['higher'] == spot['others']:
        return 'the lowest of all preachers'
    return f'higher than {percent(spot)}% of preachers'


def share_words(name: str, his: float | None, typical: float | None) -> str:
    """'8% of his passages (typical preacher: 0%)'; free measures keep their own units."""
    if name in free.DIMENSIONS:
        return f'{value_text(name, his)} (typical preacher: {value_text(name, typical)})'
    return f'{his:.0%} of his passages (typical preacher: {typical:.0%})'


def weight_words(weight: float) -> str:
    return {1: 'counts once', 2: 'counts double', 3: 'counts triple'}.get(weight, f'counts {weight:g}x')


def context(pastor: str, fit: Mapping, table: Mapping, dimensions: Sequence[str]) -> dict:
    """Everything the reader-facing sections need, computed against the same pool the fit reading ranked."""
    row = fit['pastors'][pastor]
    ranked = [p for p in fit['ranked'] if fit['pastors'][p].get('want_fit') is not None]
    others = [fit['pastors'][p] for p in ranked if p != pastor]
    fits = [fit['pastors'][p]['want_fit'] for p in ranked]
    wants = {cid: place(w['score'], [o['wants'].get(cid, {}).get('score') for o in others])
             for cid, w in row['wants'].items()}
    traits = {}
    for name in dict.fromkeys(dimensions):
        value = table.get(pastor, {}).get(name, {}).get('value')
        pool = [table[p].get(name, {}).get('value') for p in table if p != pastor]
        present = [v for v in pool if v is not None]
        spot = place(value, pool)
        if spot is not None:
            traits[name] = dict(spot, value=value, median=statistics.median(present))
    # Overall place follows his rank (floors included), so the bar never contradicts "N of M".
    below_him = len(ranked) - row['rank']
    overall = (dict(lower=below_him, higher=row['rank'] - 1, others=len(ranked) - 1,
                    place=below_him / (len(ranked) - 1)) if len(ranked) > 1 and 'rank' in row else {})
    return dict(overall=dict(overall, low=min(fits), median=statistics.median(fits), high=max(fits)) if fits else {},
                wants=wants, traits=traits, ranked=len(ranked),
                below_floor=sum(1 for p in ranked if fit['pastors'][p].get('below_floor')))


def how_to_read(ctx: Mapping) -> list[str]:
    n = ctx['ranked'] - 1
    return ['> **How to read these numbers.** Each preacher is compared with the other '
            f'{n} preachers in our collection who have at least 3 analyzed sermons. The bar shows his place among them:  ',
            f'> {cells(BAR_CELLS)} higher than all of them  ',
            f'> {cells(5)} in the middle  ',
            f'> {cells(0)} lower than all of them  ',
            '> The numbers come from counting what each passage of his sermons is about and does, '
            'not from the AI writer.', '']

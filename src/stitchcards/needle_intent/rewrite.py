import unicodedata
from ..primitives import integer, key, real
import re

from .contracts import Span, normalize_with_offsets, normalized
from ..primitives import Problem


WORDS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.:-][a-z0-9]+)*|[^\W_\u3400-\u9fff]+', re.UNICODE)
FILLERS = frozenset({'找', '查', '问', '看', '借', '办', '调', '配', '约', '还有呢', '同前', '呢', 'where', 'please'})


def tokens(value):
    return tuple(dict.fromkeys(word.group(0) for word in WORDS.finditer(normalized(value))
                               if word.group(0) not in FILLERS))


def literal_matches(query, aliases, locale, at):
    seen = set()
    for alias in aliases:
        if not alias['from'] <= at < alias['until'] or alias['locale'] not in ('any', locale):
            continue
        surface = normalized(alias['term'])
        if not surface.strip():
            continue
        left = r'(?<![a-z0-9])' if 'a' <= surface[0] <= 'z' or surface[0].isdigit() else ''
        right = r'(?![a-z0-9])' if 'a' <= surface[-1] <= 'z' or surface[-1].isdigit() else ''
        for match in re.finditer(left + re.escape(surface) + right, query):
            rank = alias['priority'] * 2 + int(alias['locale'] == locale and locale != 'any')
            candidate = (match.start(), match.end(), normalized(alias['target']), rank)
            if candidate not in seen:
                seen.add(candidate)
                yield candidate


def select_matches(options):
    from bisect import bisect_right
    windows = sorted(options,key=lambda part:(part[1],part[0],part[2],part[3]))
    ends = [part[1] for part in windows]
    optimum = [(0, ())]
    for index, current in enumerate(windows):
        begin, finish, _, importance = current
        best_weight, chosen = optimum[bisect_right(ends,begin,0,index)]
        trial = (best_weight + finish-begin + importance, chosen+(current,))
        existing = optimum[-1]
        optimum.append(min((trial,existing),key=lambda item:(-item[0],len(item[1]),item[1])))
    return optimum[-1][1]


def expand(raw, aliases, locale, at):
    query, positions = normalize_with_offsets(raw)
    negative = [item.span() for item in re.finditer(r'(?<!\S)(?:[-!]|排除:)[^；;,，、\s]+', query)]
    allowed = (item for item in literal_matches(query, aliases, locale, at)
               if not any(item[0]<end and start<item[1] for start,end in negative))
    selected = select_matches(tuple(allowed))
    replacements, chunks = [], []
    cursor = 0
    for start, finish, target, priority in selected:
        left, right = positions[start][0], positions[finish - 1][1]
        if replacements and left < replacements[-1].stop:
            continue
        chunks.extend((raw[cursor:left], ' ', target, ' '))
        replacements.append(Span(left, right, raw[left:right], target, priority))
        cursor = right
    chunks.append(raw[cursor:])
    changed = ' '.join(''.join(chunks).split())
    if len(changed) > 640:
        raise Problem('QUERY_EXPANSION_TOO_LARGE')
    return changed, tuple(replacements)


def signed_terms(raw):
    paths = {True:[],False:[]}
    for split in re.split('[，；、,;\\s]+', raw):
        if split.startswith('排除:'):
            pieces, deny = split[3:],True
        else:
            pieces = split.lstrip('!-')
            deny = pieces != split
        paths[deny].extend(tokens(pieces))
    return tuple(dict.fromkeys(paths[False])),tuple(dict.fromkeys(paths[True]))

INLINE_FOCUS = re.compile(r'(?<!\S)级别=([^，；、,;\s]+)')


def extract_focus(body, facts):
    qualifier = None
    filtered = dict(facts)
    for occurrence in INLINE_FOCUS.finditer(body):
        value = unicodedata.normalize('NFKC',occurrence[1])
        try:
            parsed = integer(int(value), 'level')
        except (ValueError, OverflowError):
            raise Problem('INVALID_INLINE_LEVEL', 'level') from None
        if qualifier is not None and qualifier != parsed:
            raise Problem('CONFLICTING_INLINE_LEVEL', 'level')
        qualifier = parsed
    if qualifier is not None:
        if 'level' in filtered and filtered['level'] != qualifier:
            raise Problem('CONFLICTING_INLINE_LEVEL', 'level')
        filtered['level'] = qualifier
    masked = INLINE_FOCUS.sub(lambda match: ' '*len(match[0]),body)
    return masked, filtered

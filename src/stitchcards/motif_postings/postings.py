from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from math import sqrt


def sparse_counts(values):
    result = Counter()
    for contents, multiplier in values:
        for token in fragments(contents):
            result[token] += multiplier
    return result


def squared(vec):
    return sum(weight * weight for weight in vec.values())


class Postings:
    def __init__(self, rows):
        self.documents = {entry['key']:entry for entry in rows}
        self.display, self.tags = {}, {}
        counts = Counter()
        documents = {}
        for ref, entry in self.documents.items():
            fields = searchable(entry['label']), searchable(entry['body'])
            official = tuple(searchable(alias) for alias in entry['tags'])
            self.display[ref], self.tags[ref] = fields, official
            vector = sparse_counts([(fields[0],5),(fields[1],1),*((value,3) for value in official)])
            documents[ref] = vector
            counts.update(vector.keys())
        self.idf = {piece:1+log1p(len(documents)/count) for piece,count in counts.items()}
        self.vectors = {}
        for reference, weights in documents.items():
            logarithmic = {word:(1+log1p(count))*self.idf[word] for word,count in weights.items()}
            norm = sqrt(squared(logarithmic))
            self.vectors[reference] = {word:value/norm for word,value in logarithmic.items()} if norm else {}

    def lexical(self, text, eligible):
        concept = {part for phrase in text for part in fragments(phrase)} & self.idf.keys()
        if not concept:
            return {}
        vector = {word:self.idf[word] for word in concept}
        magnitude = sqrt(squared(vector))
        result = {}
        for key in eligible:
            indexed = self.vectors[key]
            aligned = sorted(concept & indexed.keys())
            if aligned:
                result[key] = sum(vector[word]*indexed[word] for word in aligned)/magnitude
        return result

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms if term in title or term in detail or term in self.tags[name])

    def secondary(self, terms, eligible):
        def shingles(text):
            return {piece for piece in fragments(text) if len(piece)==2}
        requested = set().union(*(shingles(term) for term in terms))
        if not requested:
            return {}
        measure = {}
        for name in eligible:
            label, body = self.display[name]
            target = shingles(' '.join((label, *self.tags[name])))
            common = requested & target
            if common:
                measure[name] = len(common)/len(requested|target)
            elif any(term in body for term in terms):
                measure[name] = 0.05
        return measure


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


from collections import defaultdict


def published_families(index, references, wanted, level):
    pieces = defaultdict(dict)
    for packet_id in references:
        offers = index[packet_id]['fields']
        if offers['level'] != level or not offers['stock']:
            continue
        for name in wanted.intersection(offers['families']):
            pieces[name][packet_id] = (offers['stock'], offers['claim_cap'], offers['kit'])
    return pieces


def domain_lane(postings, intent, candidates):
    wanted = intent.facts.get('families')
    if not isinstance(wanted,list) or not all(isinstance(technique,str) for technique in wanted):
        return {}
    bundles = intent.facts.get('bundles')
    if type(bundles) is not int or bundles < 1:
        return {}
    techniques = published_families(postings.documents,candidates,set(wanted),intent.facts.get('level'))
    kit = intent.facts.get('include_kit') is True
    priorities = Counter()
    for _, slips in sorted(techniques.items()):
        possible = [packet for packet,(stock,cap,requires_kit) in slips.items() if min(stock,cap) >= bundles and (kit or not requires_kit)]
        if possible:
            rarity = 1.0 / len(possible)
            for packet in possible:
                priorities[packet] += rarity
    return priorities

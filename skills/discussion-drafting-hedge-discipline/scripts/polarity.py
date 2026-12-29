"""Advisory, clause-local null-result check; never establishes significance."""
import re

NEGATIVE = re.compile(
    r'未(?:见|能|观察到|显示|发现|检出|达到|出现|改变|升高|降低|增加|减少|改善|显著)|'
    r'无(?:显著|统计学|明显|差异|关联|变化|相关)|没有(?:观察到|发现|显著|明显|统计学|差异|变化)|'
    r'不(?:显著|具有统计学|存在显著|在.{0,14}范围内)|未达|差异为阴性|'
    r'\b(?:no (?:statistically )?(?:significant|change|difference|association)|'
    r'did not|not (?:statistically )?significant|not observed|unchanged)\b', re.I)
# Result-language alone must never identify an endpoint. Keep numbers and
# content words so that a different outcome with the same wording cannot vote.
GENERIC = re.compile(r'阴性结果|阴性与边界结果|观察到|显著|统计学|变化|差异|改变|明显|相关|影响|发现|增加|降低|升高|没有|未见|无|未|'
                     r'\b(?:significant(?:ly)?|statistically|result|results|changed?|changes|difference|differences|observed|was|were|the|and|not|did|no|in|of|to)\b', re.I)


def anchors(text):
    pieces = re.findall(r'[a-z]{3,}|[\u3400-\u9fff]+|\d+(?:\.\d+)?', GENERIC.sub(' ', NEGATIVE.sub(' ', text.casefold())))
    terms = set()
    for part in pieces:
        if '\u3400' <= part[0] <= '\u9fff':
            terms.update(part[i:i+2] for i in range(len(part)-1))
        else:
            terms.add(part)
    return terms


def locate(source, draft):
    target = anchors(source)
    # For a multi-part observation, align its actual negative predicate,
    # not the more verbose numerical preamble.
    scope = re.search(r'[^；;，,。]*不在[^；;，,。]{0,14}范围内', source)
    if scope and anchors(scope[0]):
        target = anchors(scope[0])
    candidates = []
    for line, paragraph in enumerate(draft.splitlines(), 1):
        for clause in re.split(r'[。；;！？!?]|(?<!\d)\.(?=\s|$)|(?<=\d)\.(?=\s+[A-Z])', paragraph):
            pieces = []
            # A comma inside a confidence interval doesn't split the claim.
            masked = re.sub(r'[(（][^()（）]*[)）]', lambda m: ' ' * len(m[0]), clause)
            start = 0
            cuts = [(m.start(), m.end()) for m in re.finditer(r'[，]|,(?!\d)|\bbut\b|而(?=\S)|但是', masked)]
            for stop, pos in cuts + [(len(clause), len(clause))]:
                piece = clause[start:stop].strip()
                start = pos
                if not piece:
                    continue
                # A bare predicate after a comma can depend on the preceding
                # subject. Never propagate a negative to another named subject.
                neg = NEGATIVE.search(piece)
                if pieces and neg and neg.start() == 0 and not anchors(piece):
                    at = clause.rfind(pieces[-1], 0, stop)
                    pieces[-1] = clause[at:stop].strip()
                else:
                    pieces.append(piece)
            for piece in pieces:
                neg = NEGATIVE.search(piece)
                shared = anchors(piece) & target
                lexical = [x for x in shared if not x[0].isdigit()]
                if scope and not re.search(r'范围|界限|量级|区间', piece):
                    continue
                if lexical:
                    candidates.append((len(shared), len(lexical), bool(neg), line, piece))
    if not candidates:
        return {'supported': False, 'reason': 'no_local_anchor'}
    best = max(x[:2] for x in candidates)
    tied = [x for x in candidates if x[:2] == best]
    match = next((x for x in tied if not x[2]), tied[0])
    return {'supported': all(x[2] for x in tied), 'locator': f'draft:L{match[3]}',
            'quote': match[4][:120], 'reason': 'check_local_polarity', 'ties': len(tied)}

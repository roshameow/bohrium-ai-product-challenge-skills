"""Conservative, extractive edit proposals. Only delete surface hedges when
an entire independent record sentence witnesses the remaining wording.
The output is an editorial aid, not a conclusion about causality or truth.
"""
from collections import defaultdict
import itertools
import re
PREFACE = re.compile(r'^(?:我们|作者|笔者)?(?:水平有限|才疏学浅|能力所限)[，,：:]\s*')
COURTESY = re.compile(r'(?:本研究|我们|作者|笔者)?(?:水平有限|才疏学浅|能力所限|难免有误|难免疏漏)(?:[，,](?:恳请谅解|敬请指正|恳请赐教|敬请批评))?')
TAG = re.compile(r'^[（(](?:必要限定|限制|设计边界|条件|数值|阴性结果|比较基线|研究状态|作者建议|引注|例外|numeric|number|limitation|design[\s_-]*boundary|condition|negative(?: result)?|baseline|status|recommendation|citation|exception|required)[）)]\s*', re.I)
PROTECTED = re.compile(r'[“”「」『』"‘’]|\b(?:verbatim|locked)\b', re.I)
EN_HEDGES = ('to some extent', 'to a certain extent', 'in some respects', 'might', 'could', 'possibly',
             'perhaps', 'potentially', 'somewhat', 'seemingly', 'apparently', 'arguably', 'presumably', 'tentatively', 'may')
MODALS = {'may', 'might', 'could'}
IRREGULAR = {'be': ['is', 'are', 'was', 'were'], 'have': ['has', 'had'], 'do': ['does', 'did'],
             'rise': ['rises', 'rose'], 'fall': ['falls', 'fell'], 'grow': ['grows', 'grew'], 'lead': ['leads', 'led'],
             'show': ['shows', 'showed'], 'become': ['becomes', 'became'], 'drop': ['drops', 'dropped'],
             'remain': ['remains', 'remained'], 'affect': ['affects', 'affected']}
def key(text): return re.sub(r'\s+', ' ', text.strip()).rstrip('。！？!?.').strip()
def build_index(items):
    index = defaultdict(list)
    for item in items:
        if item.get('truncated') or item.get('grade') == 'redundant':
            continue
        # Match the whole line, not a substring stripped of its leading condition.
        body = TAG.sub('', item['text'])
        if not body.strip().endswith(('？','?')) and key(body):
            index[key(body)].append(item)
    return index
def hedge_markers(policy):
    base = list(policy.get('hedge_lexicon', {}).get('hedge_stack_markers', [])); return base + [m for m in EN_HEDGES if m not in base]
def _marker_re(markers):
    def alt(group):
        return '|'.join(re.escape(m) for m in sorted(group, key=lambda s: (-len(s), s)))
    cjk = [m for m in markers if not re.search(r'[A-Za-z]', m)]
    lat = [m for m in markers if re.search(r'[A-Za-z]', m)]
    parts = ([alt(cjk)] if cjk else []) + ([r'(?<![A-Za-z])(?:' + alt(lat) + r')(?![A-Za-z])'] if lat else [])
    return re.compile('|'.join(parts),re.I)
def hedge_marker_hits(text, policy):
    markers = hedge_markers(policy)
    found = {m.group(0).casefold() for m in _marker_re(markers).finditer(text or '')}
    return [m for m in markers if m in found]
def _clean(text):
    text = re.sub(r'[ \t]{2,}', ' ', text)
    return re.sub(r'[ \t]+([,.;:!?])', r'\1', re.sub(r'(?<=[\u3400-\u9fff])[ \t]+(?=[\u3400-\u9fff])', '', text))
def _inflections(word):
    w = word.lower()
    if w in IRREGULAR: forms = IRREGULAR[w]
    elif w.endswith('e'): forms = [w + 's', w + 'd']
    elif len(w) > 1 and w.endswith('y') and w[-2] not in 'aeiou': forms = [w[:-1] + 'ies', w[:-1] + 'ied']
    elif w.endswith(('s', 'x', 'z', 'ch', 'sh', 'o')): forms = [w + 'es', w + 'ed']
    else: forms = [w + 's', w + 'ed']
    forms = list(dict.fromkeys(forms))
    return [f.capitalize() for f in forms] if word[:1].isupper() else forms
def _repair(out, sites):
    if not sites or len(sites) > 4: return [out]
    options = [[word] + _inflections(word) for _, word in sites]
    total = 1
    for option in options: total *= len(option)
    if total > 64: return [out]
    results = []
    for combo in itertools.product(*options):
        pieces, cursor = [], 0
        for (pos, word), repl in zip(sites, combo):
            pieces.extend((out[cursor:pos], repl)); cursor = pos + len(word)
        pieces.append(out[cursor:]); results.append(''.join(pieces))
    return list(dict.fromkeys(results))
def _preserves(text, replacement, policy):
    nums = re.compile(r'(?<![A-Za-z0-9_.])\d+(?:\.\d+)?')
    if nums.findall(text) != nums.findall(replacement): return False
    lex = policy.get('guard_lexicon', {})
    keys = ('negation_markers', 'scoped_negation_markers', 'limitation_markers',
            'condition_markers', 'exception_markers', 'boundary_markers', 'baseline_markers')
    cues = {c for k in keys for c in lex.get(k, []) if c and (len(c) > 1 or c.isascii())}
    return all(replacement.count(c) >= text.count(c) for c in cues if c in text)
def variants(text, policy):
    stripped = PREFACE.sub('', text)
    if stripped != text:
        yield stripped
    word = _marker_re(hedge_markers(policy))
    stack_re = re.compile(r'(?:' + word.pattern + r')(?:\s*(?:' + word.pattern + r'))+',re.I)
    stacks = []
    for m in stack_re.finditer(text):
        ms = word.findall(m.group())
        if any(x in ('约为', '差不多', '大致') for x in ms) or re.match(r'\s*[+−-]?\d', text[m.end():]): continue
        stacks.append((m.start(), m.end(), ms, list(dict.fromkeys([''] + ms))))
    if not stacks: return
    # Do not conflate a calendar month, initials or a quoted claim with a modal verb.
    if re.search(r'\bMay\s+(?:[0-9]|of\b)|\bin May\b|\bMay\s+(?:possibly|perhaps)\s+\d', text): return
    total = 1
    for stack in stacks: total *= len(stack[3])
    combos = itertools.product(*(s[3] for s in stacks)) if total <= 64 else [tuple('' for _ in stacks)]
    latin = any(re.search(r'[A-Za-z]', x) for s in stacks for x in s[2])
    for combo in combos:
        pieces, sites, cursor, removed = [], [], 0, 0
        for (start, end, markers, _), keep in zip(stacks, combo):
            pieces.extend((text[cursor:start], keep))
            if any(x.casefold() in MODALS and x != keep for x in markers):
                sites.append(start - removed + len(keep))
            removed += (end - start) - len(keep)
            cursor = end
        pieces.append(text[cursor:])
        out, fixes = ''.join(pieces), []
        for pos in sites:
            found = re.match(r'[ \t]*([A-Za-z]+)', out[pos:])
            if found: fixes.append((pos + found.start(1), found.group(1)))
        for candidate in _repair(out, fixes):
            yield _clean(candidate) if latin else candidate
def reconcile(span, index, policy):
    if span.get('locked') or span['decision']=='keep':
        return
    text = span['text']
    def review(why):
        span.update(decision='review', reason=why, basis_status='needs_authoring',
                    matched_source_items=[], linkage='none')
    if re.search(r"(?<!\w)'[^'\n]+'(?!\w)|\x60",text) or PROTECTED.search(text) or span.get('truncated') or re.search(r'[?？]', span.get('ending','')):
        return review('可能含引语或不完整文本，先定位授权边界及完整原句。')
    if key(text) in index:
        span.update(decision='keep', grade='necessary', reason='记录中存在完整同文表述；不可仅因措辞像退让而删除。',
                    matched_source_items=[i['item_id'] for i in index[key(text)]], linkage='exact', basis_status='not_required')
        return
    if not index:
        return review('没有可逐句核实的研究记录，不能断言该限制无来源。')
    raw_choices = {v: index[key(v)] for v in variants(text, policy) if len(key(v)) >= 4 and key(v) in index}
    choices = {v: w for v, w in raw_choices.items() if _preserves(text, v, policy)}
    if raw_choices and not choices:
        return review('候选改写会改变数值或删去必要限定/否定，保留原文并人工核对。')
    if len(choices) == 1:
        replacement, witnesses = next(iter(choices.items()))
        span.update(decision='rewrite', grade='mixed', replacement=replacement,
                    matched_source_items=[i['item_id'] for i in witnesses], linkage='exact_after_cut',
                    basis_status='provided', reason='只去除叠加的弱化语或自谦前缀，余文逐句对应记录。确认范围后再回放。')
    elif not choices and COURTESY.fullmatch(text) and not span['necessary_elements']:
        span.update(decision='delete', grade='redundant', matched_source_items=[], linkage='none',
                    reason='整句只有自谦客套；确认并非原样引用、署名或锁定文字后才删除。', basis_status='provided')
    else:
        review('多个力度均有原句对应，请核准适用条件。' if choices else
               '未找到可唯一回放的删改。核查真实限制、比较基准和结论力度；不得凭共享数字认定依据。')

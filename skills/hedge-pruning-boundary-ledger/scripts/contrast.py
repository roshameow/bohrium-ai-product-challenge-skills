"""Conservative, extractive edit proposals. Only delete surface hedges when
an entire independent record sentence witnesses the remaining wording.
The output is an editorial aid, not a conclusion about causality or truth.
"""
from collections import defaultdict
import re


PREFACE = re.compile(r'^(?:我们|作者|笔者)?(?:水平有限|才疏学浅|能力所限)[，,：:]\s*')
COURTESY = re.compile(r'(?:本研究|我们|作者|笔者)?(?:水平有限|才疏学浅|能力所限|难免有误|难免疏漏)(?:[，,](?:恳请谅解|敬请指正|恳请赐教|敬请批评))?')
TAG = re.compile(r'^（(?:必要限定|限制|设计边界|条件|数值|阴性结果|比较基线|研究状态|作者建议|引注|例外)）\s*')
PROTECTED = re.compile(r'[“”「」『』"‘’]|\b(?:verbatim|locked)\b', re.I)


def key(text):
    return re.sub(r'\s+', ' ', text.strip()).rstrip('。！？!?').strip()


def build_index(items):
    index = defaultdict(list)
    for item in items:
        if item.get('truncated') or item.get('grade') == 'redundant':
            continue
        # Match the whole line, not a substring or a sentence stripped of
        # its leading condition. Markdown examples and headings are not proof.
        body = TAG.sub('', item['text'])
        if not body.strip().endswith(('？','?')) and key(body):
            index[key(body)].append(item)
    return index


def variants(text, policy):
    stripped = PREFACE.sub('', text)
    if stripped != text:
        yield stripped
    words = sorted(set(policy['hedge_lexicon']['hedge_stack_markers']), key=lambda s: (-len(s), s))
    word = re.compile('|'.join(map(re.escape, words)))
    # Only a single contiguous stack may change; isolated modal verbs,
    # approximate numbers, polarity, and all other text remain untouched.
    for match in re.finditer('(?:'+word.pattern+'){2,}', text):
        markers = word.findall(match.group())
        if any(m in ('约为','差不多','大致') for m in markers):
            continue
        if re.match(r'\s*[+−-]?\d', text[match.end():]):
            continue
        for keep in dict.fromkeys([''] + markers):
            yield text[:match.start()] + keep + text[match.end():]


def reconcile(span, index, policy):
    if span.get('locked') or span['decision']=='keep':
        return
    text = span['text']
    def review(why):
        span.update(decision='review', reason=why, basis_status='needs_authoring',
                    matched_source_items=[], linkage='none')
    if PROTECTED.search(text) or span.get('truncated') or re.search(r'[?？]', span.get('ending','')):
        return review('可能含引语或不完整文本，先定位授权边界及完整原句。')
    if key(text) in index:
        span.update(decision='keep', grade='necessary', reason='记录中存在完整同文表述；不可仅因措辞像退让而删除。',
                    matched_source_items=[i['item_id'] for i in index[key(text)]], linkage='exact', basis_status='not_required')
        return
    if not index:
        return review('没有可逐句核实的研究记录，不能断言该限制无来源。')
    choices = {v: index[key(v)] for v in variants(text, policy) if len(key(v)) >= 4 and key(v) in index}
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

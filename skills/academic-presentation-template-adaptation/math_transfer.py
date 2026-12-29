"""Native editable math with an explicit DrawingML alternative for older readers."""
from copy import deepcopy
from lxml import etree as ET

A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
M = 'http://schemas.openxmlformats.org/officeDocument/2006/math'
A14 = 'http://schemas.microsoft.com/office/drawing/2010/main'
MC = 'http://schemas.openxmlformats.org/markup-compatibility/2006'


def linear(node):
    """Conservative linear notation. Never concatenate an unknown operator's children."""
    name = ET.QName(node).localname
    ns = ET.QName(node).namespace
    if ns == A14 and name == 'm':
        return ' ; '.join(linear(x) for x in node)
    if ns != M:
        raise ValueError('unexpected formula namespace')
    if name == 't':
        return node.text or ''
    def required(key):
        part = node.find('{%s}%s' % (M, key))
        if part is None:
            raise ValueError('missing ' + key)
        val = linear(part)
        if not val.strip():
            raise ValueError('empty ' + key)
        return val
    if name in ('r', 'e', 'sub', 'sup', 'num', 'den', 'oMath', 'oMathPara'):
        chunks = [linear(x) for x in node if ET.QName(x).localname not in ('rPr','oMathParaPr','ctrlPr')]
        return (' ; ' if name == 'oMathPara' else '').join(chunks)
    if name in ('sSup','sSub','sSubSup'):
        base = required('e')
        value = base if len(base) == 1 or base.isalnum() else '(' + base + ')'
        if name != 'sSup': value += '_{' + required('sub') + '}'
        if name != 'sSub': value += '^{' + required('sup') + '}'
        return value
    if name == 'f':
        kind = node.find('{%s}fPr/{%s}type' % (M,M))
        if kind is not None and kind.get('{%s}val' % M) not in ('bar','skw','lin'):
            raise ValueError('nonstandard fraction')
        return '(' + required('num') + ')/(' + required('den') + ')'
    raise ValueError('manual alternative needed for ' + name)


def equation_pair(value, font_pt):
    # Keep only a native math object. Do not copy other shapes or relationships.
    if value.tag == '{%s}AlternateContent' % MC:
        native = value.find('{%s}Choice/{%s}m' % (MC,A14))
        if native is None:
            raise ValueError('unsupported math choice')
        value = native
    if value.tag not in ('{%s}m' % A14,'{%s}oMath' % M,'{%s}oMathPara' % M):
        raise ValueError('unsupported math container')
    if any('relationships}' in key for e in value.iter() for key in e.attrib):
        raise ValueError('math contains a source relationship')
    group = ET.Element('{%s}AlternateContent' % MC, nsmap={'mc': MC,'a14': A14, 'm': M})
    choice = ET.SubElement(group, '{%s}Choice' % MC, Requires='a14')
    wrapped = deepcopy(value)
    if value.tag != '{%s}m' % A14:
        wrapped = ET.Element('{%s}m' % A14)
        wrapped.append(deepcopy(value))
    choice.append(wrapped)
    warning = None
    try:
        label = linear(wrapped)
        if not label.strip(): raise ValueError('empty formula')
    except ValueError as exc:
        warning = str(exc)
        label = '[Equation: check native slide]'
    alt = ET.SubElement(group, '{%s}Fallback' % MC)
    run = ET.SubElement(alt, '{%s}r' % A)
    ET.SubElement(run, '{%s}rPr' % A, sz=str(round(font_pt * 100)))
    ET.SubElement(run, '{%s}t' % A).text = label
    return group, label, warning

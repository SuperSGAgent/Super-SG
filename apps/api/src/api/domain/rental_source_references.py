"""Owned displayed-source set semantics, independent of suitability and price."""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SourceSetScope:
    latest: bool = False
    role: str | None = None
    hidden: bool = False
    ambiguous: bool = False
    history: bool = False


def recommendation_role(message: str) -> tuple[str | None, bool]:
    """Reduce a relative presentation predicate, not a bag of listing keywords.

    Negation composes with recipient/passive/category modifiers. An unknown,
    uncertain or contradictory predicate never widens a source set to all ads.
    Explicit referent correction replaces, rather than unions, the denied term.
    """
    correction = list(re.finditer(r'我是说|我的意思是|更正为|\b(?:I mean|rather)\b', message, re.IGNORECASE))
    if correction:
        message = message[correction[-1].end():]
    recommendation = r'推荐|\brecommend(?:ed|ations?)?\b'
    if not re.search(recommendation, message, re.IGNORECASE):
        return None, False
    if re.search(r'可能|也许|好像|是否|算不算|未必|大概|\b(?:maybe|perhaps|possibly|whether)\b', message, re.IGNORECASE):
        return None, True
    # A relative role has polarity, a presentation relation and a category.
    # E.g. "未列为合适推荐" and "not listed as suitable recommendations"
    # denote the same disclosed (not selected) set as "未推荐". Unknown
    # modifiers still fail closed below rather than becoming positive scope.
    category = r'(?:(?:合适|适合|适用|匹配|个人|正式)(?:的)?(?:选项|选择|房源|建议)?(?:的)?)?'
    relation = r'(?:作为|当成|当作|算作|列为|列入|认定为|归为|纳入)'
    negative = re.compile(
        r'(?:没(?:有)?|未|不曾|尚未|不)(?:(?:给我|向我|为我|被)|'
        + relation + category + r')*推荐|'
        r'\b(?:did\s+not|didn\x27t|have\s+not|haven\x27t|not|never)\s+'
        r'(?:(?:personally|actually|yet)\s+)?'
        r'(?:(?:listed|presented|classified|included|treated)\s+(?:as|among)\s+'
        r'(?:(?:a|the)\s+)?(?:(?:suitable|personal|appropriate)\s+)?)?'
        r'recommend(?:ed|ations?)?\b', re.IGNORECASE)
    negatives = tuple(negative.finditer(message))
    if negatives and re.search(r'不是|并非|\b(?:not the|not those)\b', message, re.IGNORECASE):
        return None, True
    positive_scope = negative.sub(lambda match: ' ' * len(match.group()), message)
    # A negative/modal qualifier outside the supported predicate grammar is
    # unresolved, never a positive selected-role shortcut.
    if re.search(r'(?:没|未|不|别)[^，。；;\n]{0,12}推荐|\b(?:may|might|could|would|should)\s+(?:\w+\s+){0,2}recommend(?:ed)?\b', positive_scope, re.IGNORECASE):
        return None, True
    if negatives and re.search(recommendation, positive_scope, re.IGNORECASE):
        return None, True
    positive = bool(re.search(r'推荐(?:给我)?(?:过)?(?:的|那|这)|'
        r'\brecommended\b|\brecommendations?\b|\byou\s+(?:did\s+)?recommend\b', positive_scope, re.IGNORECASE))
    if negatives and positive:
        return None, True
    if negatives:
        return 'disclosed', False
    return ('selected', False) if positive else (None, True)


def source_set_scope(message: str) -> SourceSetScope:
    # Input has already been restricted to owned, affirmative read clauses.
    # A literal answer/turn anchor is narrower than conversational deixis.
    # '刚才展示过的广告' can precede a pause-only answer and still identifies
    # owned displayed history; it must not be rewritten as 'the last answer'.
    latest = bool(re.search(r'(?:上一|前一)(?:条|轮|则)|前一个(?:回答|回复)|刚才(?:的|那条)?(?:回答|回复)|\b(?:last|previous)\s+(?:answer|reply|response)\b', message, re.IGNORECASE))
    role, ambiguous = recommendation_role(message)
    hidden = bool(re.search(r'没有提(?:到|及)的|未提(?:到|及)的|\b(?:not mentioned|undisclosed|unshown)\b', message, re.IGNORECASE))
    # Cumulative referents range over disclosed history only, never the search
    # frontier. A literal last-answer or role predicate still takes precedence.
    history = bool(re.search(r'(?:当前|目前|迄今|截至目前)(?:已经|已)?(?:找到|查到|展示|列出)(?:的)?(?:房源|广告|线索)|'
        r'\b(?:ads|listings|homes|leads)\s+(?:(?:we|you)\s+)?(?:have\s+)?(?:found|shown|listed)\s+so far\b',
        message, re.IGNORECASE))
    return SourceSetScope(latest, role, hidden, ambiguous, history and not (latest or role))


def scoped_source_refs(message, refs):
    """Filter temporal and presentation roles before resolving names/ordinals.

    Latest means the literal latest saved answer, even if it was control-only;
    never silently fall back to the most recent source-bearing answer.
    """
    scope = source_set_scope(message)
    if scope.hidden or scope.ambiguous:
        return (), scope
    refs = tuple(refs)
    if scope.latest or scope.role:
        latest = {ref.get('latest_turn_sequence') for ref in refs if ref.get('latest_turn_sequence') is not None}
        if len(latest) != 1:
            return (), scope
        latest_sequence = next(iter(latest))
        refs = tuple(ref for ref in refs if ref.get('display_sequence') == latest_sequence)
    if scope.role:
        refs = tuple(ref for ref in refs if ref.get('presentation_role') == scope.role)
    return refs, scope

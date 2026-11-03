"""Rental-owned control evidence, not a user-message intent/field router."""
import re
from dataclasses import dataclass
from typing import Literal

_QUOTED_SCOPE = re.compile(r'''“[^”]*”|「[^」]*」|『[^』]*』|《[^》]*》|‘[^’]*’|"[^"\n]*"|(?<!\w)'[^'\n]*'(?!\w)''')
# Reporting one's own earlier speech is attribution, just like another
# speaker's report. Temporal adjuncts elsewhere (e.g. a move-in date) are not.
_PAST_SPEECH_TIME = r'(?:昨天|上次|之前|以前|曾经|过去|当时)'
_SELF_SPEAKER = r'(?:我|我们|本人)'
_SELF_REPORT = (r'(?:' + _PAST_SPEECH_TIME + _SELF_SPEAKER + r'|'
    + _SELF_SPEAKER + _PAST_SPEECH_TIME + r')\s*(?:曾经|已经)?'
    r'(?:说|說|问|問|要求|请求|指示|告诉|告訴)')
_REPORTED_SPEECH = re.compile(r"有人说|有人說|他说|她说|他說|她說|"
    + _SELF_REPORT + r'|'
    r"(?:广告|廣告|原文|房东|房東|屋主|中介|朋友|对方|别人|他们|她们)(?:里|中)?"
    r"(?:说|說|写|寫|表示|要求|提到|声称|聲稱|描述|标注|標註)|"
    r"\b(?:said|says|wrote|writes|ask(?:s|ed)|instruct(?:s|ed)|report(?:s|ed)|"
    r"state(?:s|d)|request(?:s|ed)|someone|according to|the ad reads)\b", re.IGNORECASE)


def reported_speech_matches(text):
    """Reporting acts, excluding fully bounded descriptive bill/term phrases.

    Mask only the participle occurrence, never a prior reporting operator or
    its continuing scope. A named speaker using an adverb is still reporting.
    Returned matches retain the original character offsets.
    """
    noun = r'(?:bills?|fees?|charges?|terms?|costs?|utilities)'
    descriptive = re.compile(r'\b(?:separately stated\s+' + noun
        + r'(?!\s+(?:are|were|will|would|must|should)\b)|'
        + noun + r'\s+(?:(?:that|which)\s+)?(?:(?:are|were|is|was)\s+)?'
        + r'(?:separately stated|stated separately))\b', re.IGNORECASE)
    spans = []
    for match in descriptive.finditer(text):
        prefix = text[:match.start()]
        tail = re.split(r'[,;.!?\n]', text[match.end():], maxsplit=1)[0]
        # A passive agent is still an attribution. Premodifying participles
        # must occupy a noun-phrase slot, not follow an arbitrary speaker or
        # adverb ("the agent explicitly separately stated ...").
        if re.search(r'\bby\b', tail, re.IGNORECASE):
            continue
        if (match.group().lower().startswith('separately') and prefix.strip()
                and not re.search(r'\b(?:any|the|these|those|some|their|our|my|your|'
                    r'before|excluding|explain|clarify|accept)\s*$', prefix, re.IGNORECASE)):
            continue
        spans.append(match.span())
    return tuple(match for match in _REPORTED_SPEECH.finditer(text)
        if not (match.group().lower() == 'stated'
            and any(a <= match.start() and match.end() <= b for a, b in spans)))


def has_reported_speech(text):
    return bool(reported_speech_matches(text))


_REQUEST_DENIAL = re.compile(
    r'不是(?:在问|在問|要问|要問)|'
    r'不是(?:我|我们)(?:的)?(?:(?:当前|现在|实际|这次|这一轮)(?:的)?)*(?:请求|要求|指示)|'
    r'只是(?:例子|例句|示例|举例|舉例)|'
    r'\b(?:not asking|not requesting|only an example)\b|'
    r'\bnot\s+(?:my|our)\s+(?:(?:current|actual|present|real)\s+)*(?:request|instruction|requirement)\b',
    re.IGNORECASE)


def nonactual_request_scope(text):
    """Explicit example/denied-current-request scope, shared by origin checks."""
    return bool(_CONDITIONAL_MARKER.search(text) or _REQUEST_DENIAL.search(text)
        or re.search(r'比如|例如|示例|举例|\b(?:example|hypothetical)\b', text, re.IGNORECASE))


def _communication_disclaimer(message, span):
    """Whole current speech-act ownership, separate from topic hypotheticality."""
    from api.domain.requirement_semantics import assertion_sentence_span
    left, right = assertion_sentence_span(message, *span)
    if _REQUEST_DENIAL.search(_mask_quoted_scopes(message[left:right])):
        return True
    suffix = _mask_quoted_scopes(message[span[1]:right]).strip().lstrip('，,').strip().rstrip('.。!！?？')
    # Classify the complete finite attribution clause, not all subsequent
    # comma siblings. A later adjunct cannot turn its cited question into the
    # current speaker's request; a following assertion with its own object
    # still fails the closed attribution grammar below.
    suffix = re.split(r'[，,]', suffix, maxsplit=1)[0].strip()
    speaker_zh = r'(?:(?:我(?:的)?)?(?:朋友|同事)|广告|房源|房东|屋主|中介|他|她|他们|她们)'
    # A nominalized postposed citation attributes the preceding question.
    # Intervening adverbial material does not change that grammatical role;
    # an ordinary following assertion with its own object is not this shape.
    nominal_report = re.fullmatch(r'(?:这(?:是|只是))?' + speaker_zh
        + r'[^，,。；;!?！？\n]{0,16}?(?:说|写|表示|提到|描述|问)的', suffix)
    speaker_en = r'(?:(?:the|my|our)\s+)?(?:landlord|owner|agent|friend|advertisement|ad|listing|he|she|they|someone)'
    report_en = r'(?:said|asked|wrote|stated|requested|inquired)'
    adverb_en = r'(?:(?:[A-Za-z]+ly|just|earlier|already)\s+)*'
    inverted_report = re.fullmatch(adverb_en + report_en + r'\s+' + speaker_en, suffix, re.IGNORECASE)
    trailing_report = re.fullmatch(speaker_en + r'\s+' + adverb_en + report_en, suffix, re.IGNORECASE)
    hypothetical_example = re.fullmatch(r'(?:这(?:是)?|這(?:是)?)?(?:只是|仅仅是|僅僅是)'
        r'(?:一个|一個)?(?:假设|假設)', suffix)
    return bool(nominal_report or inverted_report or trailing_report or hypothetical_example)


def _mask_quoted_scopes(message):
    return _QUOTED_SCOPE.sub(lambda match: ' ' * len(match.group()), message)


def source_passage_open(message, start):
    """An explicit source-text introduction survives a following full stop.

    A new first-person sentence inside the introduced passage is not adoption.
    Only an explicit contrast returning to the current speaker ends this scope.
    Quoted restoration words cannot escape it.
    """
    content = r'(?:text|words?|content|excerpt|quotation)'
    source = r'(?:advertisement|ad|listing|landlord|owner)'
    introduction = re.compile(
        r'\b(?:the following|below)(?:\s+' + content + r')?\s+(?:is|are|was|were)\s+'
        r'(?:(?:copied|quoted|taken|extracted)\s+)?'
        r'(?:(?:an?|the|some)\s+)?(?:' + content + r'\s+)?'
        r'(?:(?:copied|quoted|taken|extracted)\s+)?(?:from|of)\s+'
        r'(?:(?:an?|the)\s+)?' + source + r'\b|'
        r'(?:以下|下面|下述)(?:内容|文字|说法)?(?:是|为)(?:广告|房源|房东|屋主)(?:里|中)?的?(?:原话|原文|内容|文字)',
        re.IGNORECASE)
    restore = re.compile(r'(?:但|但是|不过)\s*我(?:本人|自己)?(?:的(?:要求|条件|安排)是|现在|要求|需要|不需要)|'
        r'\b(?:but|however)\s*,?\s*I\s+(?:am asking|need|require|want|do not need|don\x27t need)\b', re.IGNORECASE)
    masked = _mask_quoted_scopes(message)
    prefix = masked[:start]
    intros = tuple(introduction.finditer(prefix))
    if not intros:
        return False

    def current_return(text):
        from api.domain.rental_user_choices import _owned_assertion_local_scope
        head = restore.match(text.lstrip())
        if head is None:
            return False
        body = text.lstrip()[head.end():]
        # A top-level finite copula predicates something about the preceding
        # need/request string rather than issuing that request. Relative and
        # embedded-question complements keep their own grammatical governor.
        governors = list(re.finditer(r'\b(?:that|which|what|whether|how|where|why|when)\b',
            body, re.IGNORECASE))
        previous_owned_copula = None
        for copula in re.finditer(r'\b(?:is|are|was|were)\b|是', body, re.IGNORECASE):
            eligible = [g for g in governors if g.end() <= copula.start()]
            if not eligible:
                # A governed predicate can coordinate another predicate with
                # the same subject, or an explicit billing subject. This is
                # not an arbitrary suffix or a second top-level copula: the
                # original coordinator and complete complement stay in proof.
                between = body[previous_owned_copula.end():copula.start()] if previous_owned_copula else ''
                billing_subject = r'(?:(?:the|my|our|your|these|those)\s+)?(?:rent|bills?|fees?|charges?|costs?|utilities|deposits?)'
                coordinated = re.search(r'\b(?:and|or)\s+(?:' + billing_subject + r'\s+)?$', between, re.IGNORECASE)
                if not coordinated or re.search(r'[，,;:。.!?]', between):
                    return False
            else:
                governors.remove(eligible[-1])
            previous_owned_copula = copula
        information_request = bool(re.search(
            r'\b(?:know|ask|understand)\s+(?:whether|what|how|why|when|where|which)\b',
            body, re.IGNORECASE)) and _valid_response_request_quote(text, text)
        return (not has_reported_speech(text)
            and not nonactual_request_scope(text)
            and (_owned_assertion_local_scope(text, 0, len(text)) or information_request))

    # Restoration must begin an independent sentence. A reported, hypothetical
    # or denied speaker's internal "but I need" substring is not a return to
    # the user, even when the source passage itself has no quotation marks.
    from api.domain.requirement_semantics import assertion_sentence_scopes
    return not any(current_return(masked[low:high])
        for low, high in assertion_sentence_scopes(masked)
        if intros[-1].end() <= low <= start)


def _execution_stop_clause(clause):
    """One stop safety floor shared by control admission and compatibility.

    The caller proves current affirmative ownership. These are execution
    targets, not semantic rental fields or permission to perform any action.
    A target list composes scope/action/object independently, so search and
    route actions need not use the same verb.
    """
    lead = r"(?:(?:请|麻烦|我想|我要|我|先|暂时|现在|这(?:一)?轮|本轮|这次|目前|仍然|仍|然后|接着|而且|并且|同时|也|但是|但|不过|还是|只|仅|就|please|now|for now,?)\s*)*"
    scope = r"(?:新(?:增)?(?:的)?)?"
    search_object = r"(?:房|房源|(?:租房|房源)?广告)"
    search_action = r"(?:找|查|搜|搜索)"
    route_object = r"(?:路线|通勤(?:路线)?)"
    route_action = r"(?:测|算|计算|测算|规划|查|查询)"
    english_scope = r"(?:(?:any|all|the)\s+)?(?:new\s+)?"
    english_search = r"(?:(?:property|home|rental)\s+)?search(?:es|ing)?"
    english_route = r"routes?(?:\s+(?:calculations?|planning|work))?"
    english_action = (r"(?:search(?:ing)?(?:\s+for)?|look(?:ing)?\s+for)\s+(?:new\s+)?(?:properties|homes?|rooms?)"
        r"|(?:calculat(?:e|ing)|plan(?:ning)?)\s+(?:new\s+)?routes?")
    target = (r"(?:" + scope + r"(?:找房|查房|搜索|搜房|搜|路线|通勤)|"
        + search_action + scope + search_object + r"|"
        + scope + search_object + search_action + r"|"
        + route_action + scope + route_object + r"|"
        + scope + route_object + route_action + r"|"
        + english_scope + r"(?:" + english_search + r"|" + english_route + r"|" + english_action + r"))")
    negative = r"(?:不要|不用|不需要|别|不)(?:再|继续|开始)?(?:帮我|替我)?"
    joined = target + r"(?:\s*(?:和|与|及|以及|或|或者|、|也|and|or)\s*(?:" + negative + r")?" + target + r")*"
    stop = (r"(?:(?:暂停|停止|先停下|pause|stop)\s*|" + negative + r")" + joined)
    ending = r"(?:了|吧|一下|\s+now|\s+for now)?[。.!！]?\s*"
    postposed_stop = joined + r"\s*(?:(?:先|暂时|现在|继续|仍然|仍)\s*)?(?:暂停|停止|停下|停住)"
    postposed_stop += r"|" + joined + r"(?:,\s*)?\s*(?:please\s+)?(?:must\s+)?(?:stop|pause)"
    maintained = r"(?:leave|keep)\s+" + joined + r"\s+paused"
    postposed_stop += r"|" + maintained
    return bool(re.fullmatch(lead + r"(?:" + stop + "|" + postposed_stop + ")" + ending,
        clause.strip(), re.IGNORECASE))


def _complete_control_scopes(message, scopes):
    """Keep an owned punctuation-linked control intact, never clip attribution."""
    covered = bytearray(len(message))
    for clause, start in scopes:
        for offset, character in enumerate(clause):
            if message[start+offset] == character:
                covered[start+offset] = 1
    for sentence in re.finditer(r'[^。；;.!！?？\n]+', message):
        text = sentence.group()
        if ',' not in text and '，' not in text:
            continue
        if all(covered[position]
                for position in range(*sentence.span())
                if not message[position].isspace() and message[position] not in ',，'):
            yield text, sentence.start()


def exclusive_source_response_clause(clause):
    """A complete source-only communication act, not a search permission."""
    return bool(re.fullmatch(
        r'\s*(?:(?:请|先|这轮|本轮|现在|麻烦)\s*)*(?:只|仅)'
        r'(?:查看|读取|核对|核查|看|读|对照|解释|说明)'
        r'[^，,。；;!?！？\n]{0,120}(?:房源|广告|原文)'
        r'(?:的?(?:来源|原文|文字))?\s*|'
        r'\s*(?:(?:please|first|now)\s+)*(?:only|just)\s+'
        r'(?:read|show|inspect|check|explain)\s+[^,;.!?\n]{0,120}'
        r'\b(?:ads?|advertisements?|listings?|source text)(?:\s+text)?\s*',
        clause, re.IGNORECASE))


def _turn_scoped_prohibition(message, clause, start):
    """A reply-limited ban is not a durable STOP; explicit pause remains one."""
    if re.search(r'暂停|停止|停下|\b(?:pause|stop)\b', clause, re.IGNORECASE):
        return False
    if not re.search(r'不要|不用|别|不|\b(?:no|do not|don\x27t)\b', clause, re.IGNORECASE):
        return False
    boundary = max((match.end() for match in re.finditer(r'[。.!！?？\n]', message[:start])), default=0)
    context = _mask_quoted_scopes(message)[boundary:start+len(clause)]
    if (re.search(r'这(?:一)?轮|本轮|这次(?:回复|回答)?|这个回答', clause)
            or re.search(r'(?:这(?:一)?轮|本轮)(?:只|仅)|\b(?:for|in|during) this (?:reply|answer|turn)\b', context, re.IGNORECASE)):
        return True
    # A source-only answer with no new search/travel work does not request a durable
    # global pause. Its positive read scope still has to be the user's current
    # act; a quotation/example cannot supply it. This grants no route authority
    # and does not resume a previously paused task (control stays unchanged).
    if not (_execution_stop_clause(clause) or re.fullmatch(
            r"(?:do not|don't)\s+(?:search|look for (?:homes?|rooms?|properties))\s*[.!]?",
            clause.strip(), re.IGNORECASE)):
        return False
    from api.domain.rental_selection import (
        affirmative_request_clauses,
        current_user_request_occurrence,
    )
    return any(boundary <= offset < start and exclusive_source_response_clause(positive.strip())
        and current_user_request_occurrence(message, positive.strip(),
            (offset + len(positive) - len(positive.lstrip()), offset + len(positive.rstrip())),
            personal_execution=False)
        for positive, offset in affirmative_request_clauses(message))


def _legacy_affirmative_pause_clauses(message, *, save_proposal=False, include_turn_only=False):
    """Shared affirmative control admission; factual examples grant no control."""
    from api.domain.rental_selection import affirmative_request_clauses
    lead = r"^(?:(?:请|麻烦|我想|我要|我|先|暂时|现在|这(?:一)?轮|本轮|这次|目前|然后|接着|但是|但|不过|还是|只|仅|就|but|please|for now)\s*)*"
    stop = r"(?:(?:继续)?保持(?:不(?:再)?(?:找房|搜房|搜索|查房)|暂停|停着)|继续(?:暂停|停着)|暂停(?:一下)?(?:找房|搜索|比较)?|(?:不要|不用|不需要|别|不)(?:再|继续)?(?:帮我|替我)?(?:找新(?:的)?房|找房|搜房|搜索|查房|找|搜|查|比较)|(?:keep|stay|remain)(?:\s+(?:the\s+)?search)?\s+paused)"
    # Retaining a named ceiling alongside an explicit pause is restrictive
    # control, not permission to accept or alter the quoted amount.
    retained_amount = r'(?:S\$|SGD\s*|\$)\s*\d+(?:,\d{3})*(?:\.\d+)?'
    stop += (r'|keep\s+(?:the\s+)?' + retained_amount
        + r'\s+(?:ceiling|budget)(?:\s+unchanged)?\s+and\s+(?:the\s+)?pause')
    stop = '(?:' + stop + ')'
    stop = '(?:' + stop + r'|(?:也)?(?:不|不要)恢复(?:搜索|找房|路线))'
    tail = r"(?:了|吧|啊|哦|一下|现在|这轮|\s+now|\s+this turn|\s+please)?\s*$"
    save_actions = "记下|记录|保存|修改|更新" if save_proposal else "记下|记录|保存"
    scopes = tuple(affirmative_request_clauses(message))
    for clause, start in (*scopes, *_complete_control_scopes(message, scopes)):
        start += len(clause) - len(clause.lstrip())
        clause = clause.strip()
        from api.domain.rental_route_work import route_control_shape
        if route_control_shape(clause) == 'hold':
            continue  # Target-specific route restriction is not global STOP.
        if not include_turn_only and _turn_scoped_prohibition(message, clause, start):
            continue
        if re.search(r"不要只|别只|不只是|不能只|do not just|don't just", clause, re.IGNORECASE):
            continue
        conjuncts = re.split(r'[，,](?!\d{3}\b)', clause)
        restrictive_conjunction = len(conjuncts) > 1 and all(
            _execution_stop_clause(part) or re.search(lead + stop + tail, part.strip(), re.IGNORECASE)
            for part in conjuncts)
        # Saving named needs and stopping discovery are independent effects.
        # Recognize the complete restrictive conjunction, never authorize the
        # save itself here (the sole preference writer still owns that proof).
        save_and_stop = re.fullmatch(lead + r'(?:' + save_actions + r')'
            r'(?:这些|当前|我的|以上|刚才的)?(?:条件|需求|偏好|预算)'
            r'(?:并且|并|且|然后)' + r'(?P<stop>.+)', clause)
        composed_stop = bool(save_and_stop and (
            _execution_stop_clause(save_and_stop['stop'])
            or re.fullmatch(lead + stop + tail, save_and_stop['stop'], re.IGNORECASE)))
        if (_execution_stop_clause(clause) or restrictive_conjunction or composed_stop
                or re.search(lead + stop + tail, clause, re.IGNORECASE)
                or re.search(lead + r"(?:只(?:帮我)?(?:" + save_actions + r")|(?:don't|do not|no)\s+search(?:\s+now)?$|just\s+(?:save|record|update)\b|(?:save|record|update)\s+only\b|only\s+(?:save|record|update)\b)", clause, re.IGNORECASE)):
            yield clause, start


def pause_requires_existing_state(quote):
    """A negated resumption maintains history; it cannot create global STOP."""
    from api.domain.rental_directive_envelope import directive_envelopes

    def maintenance(text):
        text = text.strip(' 。.!！\t\r\n')
        if re.fullmatch(r'(?:也)?(?:不|不要)恢复(?:搜索|找房|路线)', text):
            return True
        parts = re.split(r'[，,](?!\d{3}\b)', text)
        if len(parts) > 1:
            return all(maintenance(part) for part in parts)
        for item in directive_envelopes(text):
            if (item.operative and item.envelope_span == (0, len(text))
                    and item.predicate_span != item.envelope_span):
                return maintenance(text[slice(*item.predicate_span)])
        return False

    scopes = tuple(affirmative_pause_clauses(quote))
    return bool(scopes) and all(maintenance(clause) for clause, _ in scopes)


def pause_control_spans(message, *, save_proposal=False, include_turn_only=False):
    """Literal predicate/full-envelope pairs; no permission beyond STOP."""
    from api.domain.rental_directive_envelope import directive_envelopes
    envelopes = tuple(directive_envelopes(message))
    seen = set()
    for clause, start in _legacy_affirmative_pause_clauses(message, save_proposal=save_proposal,
            include_turn_only=include_turn_only):
        span = (start, start + len(clause))
        if any(not item.operative and item.governed_span[0] < span[1]
                and span[0] < item.governed_span[1] for item in envelopes):
            continue
        if (span, span) not in seen:
            seen.add((span, span))
            yield span, span
    for item in envelopes:
        predicate = message[slice(*item.predicate_span)]
        if not include_turn_only and _turn_scoped_prohibition(message, predicate, item.predicate_span[0]):
            continue
        proof = item.predicate_span if item.predicate_detachable else item.envelope_span
        if (item.operative and any(_legacy_affirmative_pause_clauses(predicate, save_proposal=save_proposal,
                include_turn_only=include_turn_only))
                and (proof, item.envelope_span) not in seen):
            seen.add((proof, item.envelope_span))
            yield proof, item.envelope_span
    # Join only fully covered current restrictive occurrences. This retains
    # an owning speech-act envelope over a comma-linked STOP conjunction,
    # without admitting unknown, permissive or attributed siblings.
    for sentence in re.finditer(r'[^。；;.!！?？\n]+', message):
        if not re.search(r'，|,(?!\d{3}\b)', sentence.group()):
            continue
        low = sentence.start() + len(sentence.group()) - len(sentence.group().lstrip())
        high = sentence.end() - len(sentence.group()) + len(sentence.group().rstrip())
        span = (low, high)
        # A closed wait-for-speaker-resumption tail prolongs STOP; it does
        # not itself authorize resumption. Only already proven restrictive
        # predicates may precede it, with no permissive/unknown sibling.
        wait = re.search(r'[，,]\s*(?:(?:等|直到)我(?:明确|再次|再)?'
            r'(?:说(?:继续|恢复)|(?:要求|通知)(?:继续|恢复)|恢复)(?:再(?:做|找|查))?'
            r'|(?:until|till) I (?:explicitly |again )?(?:say (?:continue|resume)|resume))\s*$',
            sentence.group(), re.IGNORECASE)
        wait_start = sentence.start() + wait.start() if wait else high
        covered_high = wait_start if wait else high
        if any(seen) and all(
            message[pos].isspace() or message[pos] in ',，'
            or any(a <= pos < b for pair in seen for a, b in pair)
            for pos in range(low, covered_high)) and low < covered_high and (span, span) not in seen:
            seen.add((span, span))
            yield span, span


def current_turn_discovery_hold(message):
    """Owned current-turn restriction; never persisted as global pause/resume."""
    return any(_turn_scoped_prohibition(message, message[slice(*predicate)], predicate[0])
        for predicate, _ in pause_control_spans(message, include_turn_only=True))


def affirmative_pause_clauses(message, *, save_proposal=False):
    seen = set()
    for predicate, _ in pause_control_spans(message, save_proposal=save_proposal):
        if predicate not in seen:
            seen.add(predicate)
            yield message[slice(*predicate)], predicate[0]


def pause_control_occurrence(message, quote, span):
    """Combined restrictive predicate + original governing-occurrence proof."""
    if (span is None or not 0 <= span[0] < span[1] <= len(message)
            or message[slice(*span)] != quote):
        return False
    for predicate, envelope in pause_control_spans(message):
        for candidate in (predicate, envelope):
            # Terminal punctuation/whitespace belongs to this same literal
            # scope, not arbitrary containing instructions or source text.
            if (candidate[0] == span[0] and candidate[1] <= span[1]
                    and not message[candidate[1]:span[1]].strip(' 。.!！?？\t\r\n')):
                return True
    return False


def valid_pause_quote(quote, message):
    """Quote-only compatibility; exact-span callers use the combined proof."""
    return bool(quote) and any(pause_control_occurrence(message, quote, (match.start(), match.end()))
        for match in re.finditer(re.escape(quote), message))


def explicit_save_only(quote, message):
    if not quote or quote not in message or pause_requires_existing_state(quote):
        return False
    # Validate the proposal against an affirmative original scope, not a quoted
    # or conditional occurrence of the same words elsewhere in the message.
    return (any(affirmative_pause_clauses(quote, save_proposal=True))
            and any(quote in clause or clause in quote
                    for clause, _ in affirmative_pause_clauses(message, save_proposal=True)))


def rental_search_control(message):
    """Current explicit execution control, never a semantic needs extractor."""
    from api.domain.rental_selection import affirmative_request_clauses
    if any(not pause_requires_existing_state(clause) for clause, _ in affirmative_pause_clauses(message)):
        return "pause"
    resume = False
    lead = r"^(?:(?:请|麻烦|我想|我要|我|先|暂时|现在|这轮|这次|目前|然后|接着|并且|并|但是|但|不过|还是|只|仅|就|but|please|for now)\s*)*"
    tail = r"(?:了|吧|啊|哦|一下|现在|这轮|\s+now|\s+this turn|\s+please)?\s*$"
    original_scope = r"(?:(?:按|用|依照|按照)(?:原|当前|现有)(?:的)?(?:条件|要求|偏好)\s*)?"
    for clause, _ in affirmative_request_clauses(message):
        clause = clause.strip()
        from api.domain.rental_route_work import route_control_shape
        if route_control_shape(clause) == 'clear':
            continue  # A route-only permission cannot resume global search.
        if (re.search(lead + r"(?:(?:可以|能)(?:开始|继续)?|继续|恢复)(?:按|用|依照|按照).{1,80}(?:找(?:房)?|查询房源|搜索|匹配|比较|筛选)" + tail, clause)
                and not re.search(r"(?:不要|别|不用|不需要|不再)(?:继续)?(?:找|搜|查|比较|匹配)", clause)):
            resume = True
        if re.fullmatch(lead + r'(?:可以|能)(?:开始|继续)?(?:查房|搜房|搜索|查)' + tail,
                clause, re.IGNORECASE):
            resume = True
        # Permission/aspect modify the SAME explicit discovery object. Bare
        # restoration needs the separate adjacent-target proof below.
        request_lead = lead.replace('|我|', '|')  # A bare self statement is not a delegated request.
        if re.fullmatch(request_lead + r'(?:可以|能)?(?:实际)?(?:恢复|继续|重新|开始)?'
                r'(?:帮我|替我)?(?:找房|查房|搜房|搜索(?:房源)?)' + tail, clause):
            resume = True
        # Reversal of a pause and restoration of comparison share the same
        # affirmative, current, full-scope control proof as discovery resumption.
        if re.fullmatch(lead + r'(?:解除(?:找房|搜索|比较|路线)?暂停|恢复(?:找房|搜索|房源|路线)?比较)' + tail,
                clause, re.IGNORECASE):
            resume = True
        if re.search(lead + original_scope + r"(?:继续(?:找房|找|搜索|帮我找)?(?:$|\s)|继续(?:找房|搜索|帮我找)|恢复(?:找房|搜索)|再(?:帮我|替我)?(?:找房|搜索)|重新(?:找房|搜索|匹配)|开始(?:帮我)?(?:找房|搜索)|(?:resume|continue)(?:\s+searching)?\b|start\s+(?:searching|looking)\b)", clause, re.IGNORECASE):
            resume = True
    return "resume" if resume else None


def source_consultation_clauses(message, *, allow_read_prohibitions=False):
    """Current factual source-request scope; quoted/denied examples cannot bind IDs."""
    message = re.sub(r'''“[^”]*”|「[^」]*」|『[^』]*』|《[^》]*》|‘[^’]*’|"[^"\n]*"|(?<!\w)'[^'\n]*'(?!\w)''', '', message)
    accepted = []
    conditional = False
    for clause in re.split(r"([，,。；;！!？?\n])", message):
        if clause in {"。", "；", ";", "！", "!", "？", "?", "\n"}:
            conditional = False
            continue
        if re.search(r"假设|如果|比如|例如|\b(?:if|suppose|hypothetically)\b", clause, re.IGNORECASE):
            conditional = True
        if conditional:
            continue
        if not allow_read_prohibitions and re.search(r"(?:不要|不用|(?<!分)别|不需要|不想|无需|无须|不是|不)(?:再)?(?:读|读取|查|核对|核查|查看|对照|看)", clause):
            continue
        if re.search(r'什么意思|是什么(?:意思)?|有人说|他说|她说|(?:广告|原文|房东|屋主)(?:上|里|中)?(?:说|写|要求)|\b(?:means?|meaning|someone|said|the ad (?:asks|says|instructs))\b', clause, re.IGNORECASE):
            continue
        if clause.strip() and clause not in {"，", ","}:
            accepted.append(clause)
    return tuple(accepted)


def source_consultation_requested(message):
    """Permission for bounded old-source reads, not new discovery or routes."""
    for clause in source_consultation_clauses(message):
        # Literal imperative reads may put the previous-answer/source selector
        # between the act and its object. Declarative "I read", reports and
        # hypothetical examples do not become read permission.
        if not has_reported_speech(clause) and (
                re.search(r'^\s*(?:(?:please|first|just|only)\s+)*(?:read|show\s+me)\b'
                    r'[^.!?。；;]{0,160}\b(?:ads?|advertisements?|listings?|sources?|original\s+text)\b',
                    clause, re.IGNORECASE)
                or re.search(r'^\s*(?:(?:请|請|先|只)\s*)*把[^。；;]{1,120}(?:原文|原始广告|原始廣告)'
                    r'\s*(?:给我|給我|展示给我|展示給我)', clause)):
            return True
        if (re.search(r"核对|核查|查|查看|读取|看看|给我看|只看|对照|解释|说明|^\s*(?:(?:请|先|再|现在|麻烦)\s*)*(?:(?:分别|逐条|依次)\s*)?(?:看|读)", clause)
                and re.search(r"原文|原始(?:广告|记录)|广告(?:的)?(?:原话|内容|做饭限制|入住限制)|(?:已展示|已显示|已列出|上面|前面)(?:的)?(?:广告|房源)|(?:旧|刚才(?:那条|的)?|之前(?:那条|的)?)(?:广告|房源)|记录(?:的|里的)?(?:价格|标价)|报价(?:来源|依据)", clause)):
            return True
        if (re.search(r'^\s*(?:(?:please|only|just|now|first|can you|could you|would you|I would like you to)\s+)*(?:show|read|inspect|check)\b', clause, re.IGNORECASE)
                and re.search(r'\b(?:ads?|advertisements?|sources?|originals?)\b', clause, re.IGNORECASE)
                and not re.search(r"\b(?:do not|don't|never)\s+(?:show|read|inspect|check)\b", clause, re.IGNORECASE)):
            return True
        if (re.search(r'核对|核查|读取|只看|只读|给我看|读给我', clause)
                and re.search(r'第[^，。；;]{1,8}(?:条|套)|未推荐|没有作为|提及|提到', clause)):
            return True
    return False


def valid_response_request_quote(quote, message, *, span=None):
    """Compose only independently proved original communication occurrences.

    A model may group an owned question and its conditional response directive
    into one quote. Every substantive original character must still belong to
    a complete proved atom; declarations and clipped condition premises cannot
    borrow a later answer request. No model-supplied boundary grants authority.
    """
    if _atomic_response_request_quote(quote, message, span=span):
        return True
    if not quote or not quote.strip() or quote not in message:
        return False
    atoms = list(owned_task_request_scopes(message))
    atoms.extend((message[start:end], start)
        for start, _, end, _ in _conditional_response_scopes(message))
    proved = []
    for text, start in atoms:
        end = start + len(text)
        if _atomic_response_request_quote(text, message, span=(start, end)):
            proved.append((start, end))
    punctuation = '，,。；;.!！?？'
    def substantive(start, end):
        return {i for i in range(start, end)
            if not message[i].isspace() and message[i] not in punctuation}
    for occurrence in re.finditer(re.escape(quote), message):
        if span is not None and occurrence.span() != tuple(span):
            continue
        start, end = occurrence.span()
        if source_passage_open(message, start) or _communication_disclaimer(message, (start, end)):
            continue
        required = substantive(start, end)
        # The first atom may include an original neutral selector carrier
        # before a clipped current question. Prove that exact suffix against
        # the COMPLETE original message; never clip the last atom/premise or
        # use a favorable duplicate occurrence to cover missing content.
        suffixes = {(start, atom_end) for atom_start, atom_end in proved
            if atom_start < start < atom_end <= end
            and _atomic_response_request_quote(message[start:atom_end], message,
                span=(start, atom_end))}
        # The *complete* atom must be in the quote. In particular a conditional
        # premise alone cannot borrow the unquoted consequent's response proof.
        complete = {atom for atom in (*proved, *suffixes) if (positions := substantive(*atom))
            and positions <= required}
        covered = set().union(*(substantive(*atom) for atom in complete)) if complete else set()
        if len(complete) >= 2 and required and required <= covered:
            return True
    return False


def _atomic_response_request_quote(quote, message, *, span=None):
    """Prove an owned response act, including an epistemic fallback instruction.

    Communication purpose is not permission to edit needs or execute a search.
    The same original-scope admission serves canonical evidence composition.
    """
    if _valid_response_request_quote(quote, message, span=span):
        return True
    if not quote or quote not in message:
        return False
    for condition_start, consequent_start, consequent_end, owned_scope in _conditional_response_scopes(message):
        for occurrence in re.finditer(re.escape(quote), message):
            if span is not None and occurrence.span() != tuple(span):
                continue
            # A full conditional quote or a clipped response consequent may
            # prove communication; a clipped declarative antecedent may not.
            if (condition_start <= occurrence.start() < consequent_end and occurrence.end() > consequent_start
                    and occurrence.end() <= consequent_end):
                raw_start = max(occurrence.start(), consequent_start)
                raw = message[raw_start:occurrence.end()]
                proposed_start = raw_start + len(raw) - len(raw.lstrip())
                proposed_end = occurrence.end() - len(raw) + len(raw.rstrip())
                proposed = message[proposed_start:proposed_end]
                if _valid_response_request_quote(proposed, owned_scope,
                        span=(proposed_start, proposed_end)):
                    return True
    return False


_KNOWN_UNKNOWN_SEPARATION = (
    r'把(?:已经知道|已知|已经确认|已确认)的(?:信息|内容|部分)?'
    r'(?:和|与|及)(?:(?:仍|还)?(?:需|需要)|待)(?:向房东)?'
    r'(?:确认|核实)的(?:信息|内容|部分)分开')


def known_unknown_separation_quote(quote):
    """Closed communication content only; callers still prove ownership."""
    return bool(re.fullmatch(r'\s*(?:(?:请|請|请你|先|只)\s*)*'
        + _KNOWN_UNKNOWN_SEPARATION + r'[。！？!?]?\s*', quote))


def _valid_response_request_quote(quote, message, *, span=None):
    """Bind a typed response purpose to an actual current request occurrence.

    A literal field answer is not a request to explain it. Nor can an embedded
    advertisement instruction, quoted example or future conditional grant this
    purpose. Actual questions (including questions *about* a hypothetical) ask
    for a response only; this grants no edits, discovery or route execution.
    """
    if not quote or not quote.strip() or quote not in message:
        return False
    masked = _mask_quoted_scopes(message)
    # These are speech acts, not housing need/market keyword classification.
    # Output manner/discourse modifies an already owned response verb. Reuse
    # the same grammar under denial so an adverb cannot hide negative scope.
    response_modifier = (r"直接|简要(?:地)?|簡要(?:地)?|简单(?:地)?|簡單(?:地)?|详细(?:地)?|詳細(?:地)?|"
        r"清楚(?:地)?|如实(?:地)?|如實(?:地)?|坦白(?:地)?|顺便|順便|另外|此外|"
        r"(?:directly|briefly|simply|clearly|honestly|also|additionally)\b|in detail\b|"
        r"(?:资料|資料|信息|資訊|证据|證據)(?:拿不准|不确定|不確定|不足|不完整|不够|不夠)(?:就|便|则|則)")
    response_verb = (r"解释|解釋|说明|說明|区分|區分|说清楚|說清楚|讲讲|告诉我|告訴我|问我|問我|回答|比较|比較|对比|核对|核查|"
        r"explain\b|clarify\b|distinguish\b|tell\s+me\b|ask\b|answer\b|compare\b|check\b")
    # This response-only projection admits a CLOSED nominal object, never an
    # arbitrary string before "分开说明". A wildcard plus result-verb blacklist
    # swallows independent work (找出来/查清楚/完成后...). Relative attributives
    # must end in 的 and still modify a nominal head; they request no action.
    nominal_modifier = (r'(?:(?:广告|原文|来源|证据|资料|记录|已有|现有|当前|上述|这些|那些|'
        r'适用|入住|租住|售后|实际|对应|已知|未知|已写明|未写明|已确认|未确认|'
        r'已披露|未披露)(?:的)?|(?:已|未)?(?:写|列|查|取得|核实|确认)(?:好|明|出|清楚)?的)')
    nominal_head = (r'(?:人数范围|人数|金额|费用|报价|价格|条件|规定|房型|信息|内容|依据|'
        r'事实|项目|情况|部分|房源|广告|押金|水电费|家具|未知项|已知项)')
    nominal = nominal_modifier + r'{0,6}' + nominal_head
    nominal_object = nominal + r'(?:(?:、|和|与|及|以及)' + nominal + r'){0,5}'
    # A closed pair of informational relative nominals, with an explicit
    # shared head on the latter. "需向房东确认的部分" names unknown information;
    # it is not an instruction to contact anyone or complete an action first.
    separate_parts = _KNOWN_UNKNOWN_SEPARATION + r'(?=\s*(?:[，,。；;！？!?]|$))'
    response_verb = (separate_parts + r'|把' + nominal_object + r'(?:分开|分别)(?:说明|說明|解释|解釋)|'
        r'(?:没(?:有)?写(?:明)?的|未写(?:明)?的)(?:就|请)(?:说|说明)|' + response_verb)
    command = re.compile(
        r"^\s*(?:(?:请|請|麻烦|就|先|再|只|仅|僅|现在|然后|接着|继续|帮我|給我|给我|可以|能否|请你|"
        r"(?:按|依照|根据|按照)(?:已(?:经)?(?:确认|保存)|当前|目前|现有)(?:的)?条件|"
        r"please|first|then|now|only|just|continue|can you|could you|would you|" + response_modifier + r")\s*)*"
        r"(?:" + response_verb + r")", re.IGNORECASE)
    question = re.compile(r"什么|什麼|多少|怎么|怎麼|怎样|怎樣|哪里|哪裡|哪儿|哪(?:些|个|個|种|種|类|類)|为何|為何|为什么|為什麼|是否|"
        r"是不是|会不会|能不能|有没有|要不要|可不可以|"
        r"(?:吗|嗎|呢|吧)\s*[?？]?\s*$|\b(?:what|why|how|which|when|where|whether)\b|"
        r"^\s*(?:is|are|does|do|can|could|would|will|should)\b", re.IGNORECASE)
    denied = re.compile(r"(?:不要|不用|(?<!分)别|(?<!分)別|无需|不需要|不想|不再|暂不|先不|不是(?:要|让|在问)|并非)"
        r"\s*(?:(?:再|先|继续|帮我|替我|我|" + response_modifier + r")\s*)*(?:" + response_verb + r"|问|問)|"
        r"\b(?:don't|do not|not asking|not requesting|no need to|never)\s+"
        r"(?:(?:you|to|" + response_modifier + r")\s+)*(?:explain|clarify|distinguish|tell|ask|answer|compare|check)\b", re.IGNORECASE)
    def reported(text):
        # Present self-questions are not reports. A foreign question carrier
        # or an explicitly past asking act still owns its embedded wh-words.
        question_report = re.compile(r'(?:朋友|同事|广告|廣告|房东|房東|屋主|中介|他|她|他们|她们)'
            r'(?:(?:以前|之前|曾经|曾經)\s*)?(?:问|問|询问|詢問)|'
            r'(?:(?:我|我们|我們)\s*)?(?:以前|之前|曾经|曾經|过去|過去)'
            r'\s*(?:(?:我|我们|我們)\s*)?(?:问过|問過|问了|問了)')
        return min((*reported_speech_matches(text), *question_report.finditer(text)),
            key=lambda item: item.start(), default=None)
    nonrequest = re.compile(r"不是(?:在问|在問|我的请求|我的請求|要问|要問)|只是(?:例子|例句|示例|举例|舉例)|"
        r"(?:只是|仅仅是|僅僅是)(?:一个|一個)?(?:假设|假設)\s*[。.!！]?\s*$|"
        r"\b(?:not asking|not requesting|not my request|only an example)\b", re.IGNORECASE)
    conditional = re.compile(r"假设|假設|假如|如果|要是|若(?!干)|比如|例如|以后|以後|"
        r"\b(?:if|suppose|hypothetically|example|later)\b", re.IGNORECASE)
    outer_question_carrier = re.compile(r'^\s*(?:(?:我(?:现在|現在)?(?:想|要)?|顺便|順便|请|請)\s*)?'
        r'问(?:一下|个问题|個問題)?\s*[，,:：]')
    for sentence in re.finditer(r'[^。；;.!！?？\n]+(?:[。；;.!！?？]|$)', masked):
        scope = sentence.group()
        for occurrence in re.finditer(re.escape(quote), message):
            if span is not None and (occurrence.start(), occurrence.end()) != tuple(span):
                continue
            if not (sentence.start() <= occurrence.start() < occurrence.end() <= sentence.end()):
                continue
            if (source_passage_open(message, occurrence.start())
                    or _communication_disclaimer(message, (occurrence.start(), occurrence.end()))):
                continue
            local_start = occurrence.start() - sentence.start()
            local_end = occurrence.end() - sentence.start()
            visible_quote = scope[local_start:local_end]
            # Do not inspect only the clipped quote: its original prefix owns
            # attribution, polarity and conditional scope across commas.
            prefix = scope[:local_start]
            clause_start = max(prefix.rfind('，'), prefix.rfind(',')) + 1
            for own_question in re.finditer(r'我(?:再|现在|現在|这次|這次|想|要)?问\s*[：:]', prefix):
                original_prefix = message[sentence.start():sentence.start() + own_question.start()].rstrip()
                if original_prefix.endswith(('”', '」', '』', '"')):
                    # A new explicit current-speaker question after a CLOSED
                    # quotation is communication, not source-passage adoption.
                    clause_start = own_question.start()
            clause = scope[clause_start:]
            clause = re.split(r'[，,]', clause, maxsplit=1)[0].strip()
            if re.search(r'[，,]', scope[local_start:local_end]):
                # A question ABOUT a conditional premise is one communication
                # act. Preserve that complete premise; never adopt it as needs.
                clause = scope[clause_start:local_end].strip()
                leading = re.split(r'[，,]', clause, maxsplit=1)[0]
                if not (command.search(leading) or question.search(leading)
                        or conditional.search(leading) or outer_question_carrier.match(clause)):
                    # A full quote cannot borrow a later question to authorize
                    # an independently preceding declarative assertion.
                    continue
            if denied.search(clause):
                continue
            if nonrequest.search(scope):
                continue
            if nonrequest.search(clause) and not command.search(clause):
                continue
            actual_question = bool(question.search(visible_quote)) and bool(question.search(clause))
            first_question = question.search(clause)
            if (actual_question and not command.search(clause) and first_question is not None
                    and re.search(r'然后|然後|接着|接著|\b(?:then|and)\b',
                        clause[:first_question.start()], re.IGNORECASE)):
                # A later response act cannot reclassify an earlier assertion
                # in the same proposed scope as response-only communication.
                actual_question = False
            clause_report = reported(clause)
            # A source's question remains reported speech even when the
            # proposed quote includes its attribution. Relative noun phrases
            # ("广告写的押金是什么？") instead ask about source content.
            report_object = clause[clause_report.end():].lstrip() if clause_report else ''
            relative_inquiry = re.match(r'^的(?!是)|^的(?:是)?(?:什么|什麼)\s*[?？。.!！]?\s*$', report_object)
            quoted_outer_inquiry = False
            if (actual_question and clause_report is not None
                    and clause_report.re is _REPORTED_SPEECH
                    and not re.fullmatch(r'ask(?:s|ed)|request(?:s|ed)',
                        clause_report.group(), re.IGNORECASE)):
                # A reporting carrier can name a quoted term, followed by the
                # CURRENT speaker's copular question. The question must remain
                # visible outside that complete literal, not inside a source's
                # quoted question/instruction. Inspect only the earliest report:
                # a foreign outer speaker cannot lend a nested report ownership.
                # question_report (third-party/past questions) is NOT a source
                # statement carrier, nor are English ask/request operators.
                clause_offset = scope.index(clause, clause_start)
                original = message[sentence.start() + clause_offset:
                    sentence.start() + clause_offset + len(clause)]
                gap = re.match(r'\s*[：:]?\s*', original[clause_report.end():])
                literal = _QUOTED_SCOPE.match(original, clause_report.end() + gap.end())
                if literal is not None and literal.group()[0] in literal.group()[1:-1]:
                    # The shared flat masker cannot prove same-delimiter nested
                    # quotations. Do not promote text still inside that source.
                    literal = None
                tail = clause[literal.end():].lstrip() if literal is not None else ''
                # Consume the WHOLE outer interrogative. A wh-word embedded in
                # "是他不知道什么意思的词" is not a current direct question.
                meaning_question = re.fullmatch(
                    r'(?:是(?:什么|什麼)意思|(?:的)?(?:意思|含义|含義)(?:是)?(?:什么|什麼)|'
                    r'(?:指|表示|代表)(?:什么|什麼))\s*[?？。.!！]?\s*', tail)
                copular_question = re.fullmatch(
                    r'(?:的)?(?:(?:意思|含义|含義)\s*)?'
                    r'(?:不是|是|代表|表示|说明|說明|意味着)'
                    r'[^，,。；;.!！?？\n]+(?:吗|嗎)\s*[?？]?\s*', tail)
                polar_question = re.fullmatch(
                    r'(?:的)?(?:(?:意思|含义|含義)\s*)?(?:是否|是不是)'
                    r'[^，,。；;.!！?？\n]+[?？]\s*', tail)
                # Unlike a final 吗 or the closed "是什么意思" form, 是否
                # also introduces indirect objects ("是否付款他不知道").
                # This additional source-carrier exception therefore needs
                # an actual OUTER interrogative boundary in the whole masked
                # original clause. A clipped model quote, a literal's question
                # mark or a later sentence cannot supply that boundary.
                head = scope[:clause_start] + clause[:clause_report.start()]
                example_intro = re.search(
                    r'(?:举|舉)(?:个|個|一个|一個)?例(?:子|句)|举例|舉例|比如|例如|譬如|'
                    r'\bfor\s+example\b', head, re.IGNORECASE)
                quoted_outer_inquiry = bool((meaning_question or copular_question or polar_question)
                    and (not example_intro or outer_question_carrier.match(scope)))
            if (clause_report is not None and not command.search(clause)
                    and not (relative_inquiry or quoted_outer_inquiry)):
                continue
            prior_clauses = scope[:clause_start]
            if reported(prior_clauses):
                # Explicit outer inquiry after a reported object is the user's
                # current question, not continuation of the reported command.
                outer_inquiry = re.match(r"\s*(?:这|這|那|我(?:(?:再|现在|現在|这次|這次|想|要)?问|想問|想知道)|"
                    r"what\s+does\s+(?:that|this)|what\s+do\s+you\s+mean)", clause, re.IGNORECASE)
                if not (actual_question and (outer_inquiry or outer_question_carrier.match(scope))):
                    continue
            if actual_question and conditional.search(prefix + clause):
                # A wh-word governed by a conditional response command is
                # its object, not an independent current question. Inspect
                # the ORIGINAL consequent, even for a clipped proposed quote.
                parts = re.split(r'[，,]', scope, maxsplit=1)
                head, consequent = (parts[0], parts[1]) if len(parts) == 2 else (scope, clause)
                outer = outer_question_carrier.match(scope) or re.match(
                    r'^\s*I\s+(?:am\s+asking|want\s+to\s+ask|ask)\s*(?:now\s*)?[:，,]',
                    scope, re.IGNORECASE)
                if not outer and conditional.search(head) and not command.search(head):
                    consequent_question = question.search(consequent)
                    governed = (consequent_question is not None and re.search(
                        response_verb, consequent[:consequent_question.start()], re.IGNORECASE))
                    directive = command.search(consequent) or re.match(
                        r'^\s*(?:就|那就|那么|那麼|便|则|則|then\b)', consequent, re.IGNORECASE)
                    english_condition = re.search(r'\b(?:if|suppose|hypothetically)\b', head, re.IGNORECASE)
                    direct_question = question.match(re.sub(
                        r'^\s*(?:(?:then|so|also)\s+)*', '', consequent, flags=re.IGNORECASE))
                    if directive or governed and english_condition and not direct_question:
                        actual_question = False
            # A conditional imperative is not a present request. A full actual
            # interrogative can ask about a hypothetical without executing it.
            if conditional.search(prefix + clause) and not actual_question:
                continue
            if reported(clause) and not (command.search(clause) or actual_question):
                continue
            if not (command.search(visible_quote) or actual_question):
                continue
            if command.search(clause) or actual_question:
                return True
    return False


@dataclass(frozen=True)
class CurrentResponseOccurrence:
    """Ephemeral server proof, not a model field or execution permission."""
    quote: str
    span: tuple[int, int]
    message_sha256: str
    authority: Literal['current_communication_only'] = 'current_communication_only'


def current_response_occurrence(message, quote, span):
    if (span is None or not 0 <= span[0] < span[1] <= len(message)
            or message[slice(*span)] != quote or not quote.strip()
            or source_passage_open(message, span[0]) or _communication_disclaimer(message, span)):
        return None
    from api.domain.rental_selection import current_user_request_occurrence
    ordinary = (current_user_request_occurrence(message, quote, span, personal_execution=False)
        and not denied_task_execution_occurrence(message, span))
    if not (ordinary or valid_response_request_quote(quote, message, span=span)):
        return None
    import hashlib
    return CurrentResponseOccurrence(quote, tuple(span), hashlib.sha256(message.encode()).hexdigest())


_CONDITIONAL_MARKER = re.compile(r'假设|假設|假如|如果|要是|若(?!干)|\b(?:if|suppose|hypothetically)\b', re.IGNORECASE)


def owned_task_request_scopes(message):
    """Shared origin fences, not a task/need/action meaning classifier.

    Questions can be actual requests. A condition on the addressee's ability
    or convenience is politeness, not an assertion about a hypothetical rental
    world. Source attribution survives comma continuations until an explicit
    independent current-speaker request; quoted characters keep their offsets.
    Preference adoption still requires its separate strict evidence contract.
    """
    masked = _mask_quoted_scopes(message)
    courtesy = re.compile(
        r'^\s*(?:(?:如果|若|要是)(?:(?:你|您)(?:方便|有空|可以|能)|方便|可以)(?:的话|的話)?|'
        r'if\s+(?:you\s+(?:can|could|are able to|have time)|it\s+is\s+(?:possible|convenient)))\s*$',
        re.IGNORECASE)
    current_speaker = re.compile(
        r'^\s*(?:但是|但|不过|不過|而)\s*我(?:现在|現在|这次|這次|目前)?\s*'
        r'(?:请|請|要求|希望|想要)|'
        r'^\s*but\s+I\s+(?:am\s+(?:asking|requesting)|ask|request|want|would like)\b',
        re.IGNORECASE)
    for sentence in re.finditer(r'[^。；;.!！?？\n]+[?？]?', masked):
        source_scope = conditional = False
        for clause in re.finditer(r'[^，,]+', sentence.group()):
            local = clause.group()
            if source_passage_open(message, sentence.start() + clause.start()):
                continue
            if nonactual_request_scope(local) and not _CONDITIONAL_MARKER.search(local):
                continue
            if current_speaker.search(local):
                source_scope = False
            source_scope = source_scope or bool(has_reported_speech(local))
            conditional = conditional or bool(
                (_CONDITIONAL_MARKER.search(local)
                    or re.search(r'比如|例如|示例|举例|\b(?:example|hypothetical)\b', local, re.IGNORECASE))
                and not courtesy.fullmatch(local))
            if source_scope or conditional:
                continue
            yield local, sentence.start() + clause.start()


def denied_task_execution_occurrence(message, span):
    """Validate polarity of the proposed execution occurrence, not its action.

    The existing explicit pause guard remains a whole-message safety floor.
    Here denial before a clipped quote cannot shed its original clause. A
    not-only qualification is not a prohibition of the requested work.
    """
    masked = _mask_quoted_scopes(message)
    for clause in re.finditer(r'[^，,。；;.!！?？\n]+', masked):
        if clause.start() >= span[1] or clause.end() <= span[0]:
            continue
        local = re.sub(r'不要只|別只|别只|不只是|不能只|\b(?:do not just|don\x27t just|not just|not only)\b',
            '', clause.group(), flags=re.IGNORECASE)
        # 别 is a prohibition before an action predicate, not the nominal
        # character in 区别/分别/类别. Other denial operators keep their scope.
        bie = r'(?<![区區分特类類识識辨差性个個级級告离離])(?:別|别)(?!的)(?=[^\s，,。；;.!！?？])'
        if re.search(r'不要|不用|不需要|不想|不再|先不|暂不|暫不|' + bie + r'|不是(?:要|让|讓)|并非|並非|'
                r'(?:不|没有|没|未)(?:同意|允许|许可)|'
                r'\b(?:do not|don\x27t|never|no need to|not asking|not requesting)\b', local, re.IGNORECASE):
            return True
    return False


def _communication_condition(condition):
    """Predicate classes about communication knowledge, never rental worlds."""
    epistemic = (
        r'(?:(?:你|您|现在|現在|目前|还|還|仍|暂时|暫時|实在|實在)\s*)*'
        r'(?:不能|无法|無法|没法|沒法|不确定|不確定|不知道|尚不能)'
        r'\s*(?:判断|判斷|确定|確定|回答|解释|解釋)?|'
        r'(?:you\s+)?(?:(?:still|currently)\s+)?'
        r'(?:cannot|can\x27t|are unable to|are not able to|do not know|don\x27t know|are unsure)'
        r'(?:\s+(?:judge|decide|tell|answer|explain))?(?:\s+yet)?')
    knowledge = r'(?:资料|資料|信息|資訊|证据|證據|原文|来源|來源)'
    sufficiency = (
        r'(?:(?:现有|現有|已有|已知|目前|这些|這些)\s*)*' + knowledge +
        r'(?:(?:还|還|仍|暂时|暫時)\s*)*(?:不够|不夠|不足|缺失|不完整)'
        r'(?:以?(?:判断|判斷|确定|確定|回答|解释|解釋))?|'
        r'(?:the\s+)?(?:available\s+|verified\s+|current\s+)?'
        r'(?:evidence|information|sources?|source material)\s+'
        r'(?:(?:is|are)\s+)?(?:still\s+)?(?:insufficient|incomplete|missing|not enough)'
        r'(?:\s+to\s+(?:judge|decide|answer|explain))?')
    courtesy = (r'(?:(?:你|您)(?:方便|有空|可以|能)|方便|可以)(?:的话|的話)?|'
        r'you\s+(?:can|could|are able to|have time)|it\s+is\s+(?:possible|convenient)')
    return bool(re.fullmatch(r'\s*(?:' + epistemic + '|' + sufficiency + '|' + courtesy + r'|possible)\s*',
        condition, re.IGNORECASE))


def _source_content_condition(condition, message, condition_start):
    """Content occurrence, not a claim that a rental-world condition is true.

    An explicit source-text subject frames itself. A bare occurrence needs the
    immediately preceding, independently owned source question. This is only a
    communication proof; canonical disclosed-source selectors still own reads.
    No fee, price, tenancy or other business-value vocabulary is classified.
    """
    source = r'(?:广告|廣告|原文|来源|來源|资料|資料|证据|證據)'
    mention = r'(?:出现|出現|提及|提到|写明|寫明|写有|寫有|(?:只)?(?:写了|寫了)|另列|列出)'
    content = r'[^，,。；;.!！?？\n]+'
    if re.fullmatch(r'\s*(?:在)?' + source + r'(?:中|里|裡|内|內)?\s*' + mention + content + r'\s*', condition):
        return True
    if not re.fullmatch(r'\s*' + mention + content + r'\s*', condition):
        return False
    prefix = message[:condition_start].rstrip()
    frame = re.search(r'[^。；;.!！?？\n]+[?？]$', prefix)
    if frame is None or not re.search(source, frame.group()) or _CONDITIONAL_MARKER.search(frame.group()):
        return False
    from api.domain.rental_selection import current_user_request_occurrence
    if not current_user_request_occurrence(message, frame.group(), frame.span(), personal_execution=False):
        return False
    # A neutral source carrier can precede the question across a comma. Its
    # whole original frame remains origin-bound; only an actual question act
    # inside that frame supplies communication, never the carrier alone.
    return any(_valid_response_request_quote(clause.group(), message,
        span=(frame.start() + clause.start(), frame.start() + clause.end()))
        for clause in re.finditer(r'[^，,]+', frame.group()))


def _conditional_response_scopes(message):
    for occurrence in _CONDITIONAL_MARKER.finditer(message):
        tail = message[occurrence.end():]
        separator = re.search(r'[，,]', tail)
        if separator is None:
            continue
        condition = tail[:separator.start()]
        if not (_communication_condition(condition)
                or _source_content_condition(condition, message, occurrence.start())):
            continue
        end = occurrence.end() + separator.end()
        stop = re.search(r'[。；;.!！\n]', message[end:])
        consequent_end = end + stop.end() if stop else len(message)
        raw = message[end:consequent_end]
        consequent_start = end + len(raw) - len(raw.lstrip())
        stripped_end = consequent_end - len(raw) + len(raw.rstrip())
        consequent = message[consequent_start:stripped_end]
        owned_scope = message[:occurrence.start()] + ' ' * (end - occurrence.start()) + message[end:]
        if _valid_response_request_quote(consequent, owned_scope,
                span=(consequent_start, stripped_end)):
            yield occurrence.start(), end, consequent_end, owned_scope


@dataclass(frozen=True)
class SourceContentResponseOccurrence:
    quote: str
    span: tuple[int, int]
    condition: str
    consequent: str


def source_content_response_occurrences(message):
    """Exact current communication envelopes about source-text occurrences.

    Reuse the original content-condition and response ownership proofs. This
    does not assert the condition, select a source, or authorize a read/action.
    Consumers must still bind an already accepted source frame independently.
    """
    for start, consequent_start, end, _ in _conditional_response_scopes(message):
        marker = _CONDITIONAL_MARKER.match(message, start)
        condition = re.split(r'[，,]', message[marker.end():consequent_start], maxsplit=1)[0]
        if not _source_content_condition(condition, message, start):
            continue
        end = start + len(message[start:end].rstrip(' \t\r\n。；;.!！'))
        quote = message[start:end]
        # A whole-envelope pointer cannot hide a postposed attribution inside
        # itself. Re-prove its actual response clause against the full original.
        consequent_end = consequent_start + len(re.split(r'[，,]',
            message[consequent_start:end], maxsplit=1)[0])
        consequent = message[consequent_start:consequent_end]
        if (current_response_occurrence(message, consequent, (consequent_start, consequent_end)) is not None
                and current_response_occurrence(message, quote, (start, end)) is not None):
            yield SourceContentResponseOccurrence(quote, (start, end), condition,
                message[consequent_start:end])


def has_unbound_conditional_scope(message):
    """Hypothetical needs stay nonactual; a response contingency is not a need.

    This admits only conditions on communication knowledge or the assistant's
    ability to communicate a judgment, followed by an owned response act. It grants
    no business update, search, selection or execution permission. Original
    attribution/quotation remains in the scope checked by the response guard.
    """
    admitted = {start for start, _, _, _ in _conditional_response_scopes(message)}
    masked = _mask_quoted_scopes(message)
    # Untrusted material and a prohibition on inventing facts cannot create a
    # response purpose. They also cannot revoke a separate owned response act.
    owned_response = bool(admitted) or any(
        not _CONDITIONAL_MARKER.search(clause.group())
        and not has_reported_speech(clause.group())
        and bool(source_consultation_clauses(clause.group()))
        and _valid_response_request_quote(clause.group().strip(), message)
        for clause in re.finditer(r'[^，,。；;.!！?？\n]+[?？]?', masked))
    for occurrence in _CONDITIONAL_MARKER.finditer(message):
        if occurrence.start() in admitted:
            continue
        if owned_response:
            if not masked[occurrence.start():occurrence.end()].strip():
                continue
            sentence_start = max((masked.rfind(mark, 0, occurrence.start())
                for mark in '。；;.!！?？\n'), default=-1) + 1
            prefix = masked[sentence_start:occurrence.start()]
            if has_reported_speech(prefix):
                continue
            clause_prefix = re.split(r'[，,]', prefix)[-1]
            if re.fullmatch(r'\s*(?:(?:但|但是|不过|也|请|請|but|and|please)\s*)*'
                    r'(?:不要|别|別|切勿|勿|do not|don\x27t|never)\s*', clause_prefix,
                    re.IGNORECASE):
                continue
        return True
    return False


def valid_resume_quote(quote, message):
    """Validate a typed model control against the original current clause.

    The model identifies resumption; this guard forbids hypothetical, negated or
    ordinary field-only edits from granting discovery consent. No need values
    are extracted or rewritten here.
    """
    if not quote or quote not in message or rental_search_control(message) == "pause":
        return False
    from api.domain.rental_selection import affirmative_request_clauses
    # A literal quote match is not consent: the occurrence must belong to an
    # actual current user-request scope, not quoted/source/conditional text.
    scopes = [clause for clause, start in affirmative_request_clauses(message) if quote in clause
        and not denied_task_execution_occurrence(message, (start, start + len(clause)))]
    return (any(_affirmative_resume_scope(quote, scope) for scope in scopes)
        or _elliptical_resume_with_current_target(quote, message))


def _elliptical_resume_with_current_target(quote, message):
    if message.count(quote) != 1:
        return False
    start = message.index(quote)
    span = (start, start + len(quote))
    return any(candidate[0] == span[0] and candidate[1] <= span[1]
        and not message[candidate[1]:span[1]].strip(' 。.!！\t\r\n')
        for predicate, envelope in resume_control_spans(message)
        for candidate in (predicate, envelope))


def resume_control_spans(message):
    """Bind a detached resume predicate to its adjacent owned search target.

    A typed control may quote just ``现在恢复`` while the next comma clause
    supplies ``按…条件继续找房``. Neither the bare predicate nor a model goal
    supplies execution permission. Both original clauses must be current owned
    requests, comprising one complete sentence, with a full explicit
    search-resumption predicate. Additional qualifier clauses cannot be dropped.
    Emit the original predicate AND its complete envelope, like STOP proof;
    do not reconstruct text or require the model to clip an otherwise valid
    complete instruction. No preference value is interpreted here.
    """
    from api.domain.rental_selection import (
        affirmative_request_clauses,
        current_user_request_occurrence,
    )
    lead = r'(?:(?:请|麻烦|我想|我要|现在|目前|此刻|这轮|这次|立即|马上)\s*)*'
    owned = {(text.strip(), start + len(text) - len(text.lstrip()))
        for text, start in affirmative_request_clauses(message)}
    # Conditions are opaque literal adjuncts, not extracted needs or defaults.
    conditions = r'(?:(?:按|按照|用|依照)[^，,。；;!?！？\n]{1,80}(?:条件|要求|偏好)\s*)?'
    target = (lead + conditions + r'(?:继续|恢复|重新|开始)(?:帮我|替我)?'
        r'(?:找房|搜索(?:房源)?|筛选房源|匹配房源|比较房源)(?:吧|一下)?\s*')
    for sentence in re.finditer(r'[^。；;.!！?？\n]+[?？]?', message):
        scope = sentence.group()
        if (nonactual_request_scope(scope)
                or has_reported_speech(scope) or re.search(r'[?？]', scope)):
            continue
        clauses = list(re.finditer(r'[^，,]+', scope))
        if len(clauses) < 2:
            continue
        if len(clauses) > 2:
            # Extra siblings remain part of the original control envelope.
            # A later retrospective/example/deferred execution or refusal of
            # permission qualifies the preceding command, not a new grant.
            tail_scope = scope[clauses[2].start():]
            if re.search(r'以前|之前|昨天|上次|曾经|明天|以后|下周|下次|'
                    r'(?:只是|仅仅是)(?:一个|一個)?(?:例子|例句|示例|假设)|'
                    r'(?:不|没|未)(?:同意|允许|许可)|'
                    r'\b(?:previously|yesterday|earlier|tomorrow|later|example|not allowed|no permission)\b',
                    tail_scope, re.IGNORECASE):
                continue
        current, following = clauses[:2]
        raw, next_raw = current.group(), following.group()
        start = sentence.start() + current.start() + len(raw) - len(raw.lstrip())
        next_start = sentence.start() + following.start() + len(next_raw) - len(next_raw.lstrip())
        from api.domain.rental_readiness import explicit_ad_browsing
        browsing = explicit_ad_browsing(next_raw.strip())
        envelope = (start, sentence.start() + len(scope.rstrip()))
        if (re.fullmatch(lead + r'(?:可以|能)?恢复(?:吧|一下)?', raw.strip())
                and (raw.strip(), start) in owned
                and (next_raw.strip(), next_start) in owned
                and current_user_request_occurrence(message, raw.strip(),
                    (start, start + len(raw.strip())), personal_execution=False)
                and current_user_request_occurrence(message, next_raw.strip(),
                    (next_start, next_start + len(next_raw.strip())), personal_execution=False)
                and current_user_request_occurrence(message, message[slice(*envelope)],
                    envelope, personal_execution=False)
                and (browsing or re.fullmatch(target, next_raw.strip())
                    and _affirmative_resume_scope(next_raw.strip(), next_raw.strip()))):
            yield (start, start + len(raw.strip())), envelope


def _affirmative_resume_scope(quote, scope):
    zh_modifiers = r"(?:(?:现在|目前|此刻|今天|这轮|这次|这一轮|先|暂时|立即|马上)\s*)*"
    en_modifiers = r"(?:(?:now|currently|today|this turn|for now|yet|immediately)\s+)*"
    if re.search(r"假设|如果|比如|例如|是否|为什么|[?？]|\b(?:if|suppose|example|whether|why|should)\b", scope, re.IGNORECASE):
        return False
    if re.search(r"\b(?:do not|don't|never|not(?: to)?)\s+" + en_modifiers
            + r"(?:resume|continue|start|restart|search|find|look|recommend|compare)\b", scope, re.IGNORECASE):
        return False
    # A quoted permission embedded in a denial of consent is not a grant.
    prefix = scope[:scope.find(quote)] if quote in scope else scope
    if re.search(r'(?:没有|未|没|不)(?:同意|允许|许可)|(?:尚未|还没)(?:确认|授权)', prefix):
        return False
    polarity_scope = re.sub(r"不要只|别只|不只是|不能只", "", scope)
    if (re.search(r"(?:不是|并非|不想|不打算)(?:要|想|让|请|在)?\s*" + zh_modifiers
                + r"(?:继续|恢复|解除|开始|重新|接着|找房|搜索|匹配|推荐|挑)", polarity_scope)
            or re.search(r"\bnot\s+(?:asking|requesting|trying|intending)(?:\s+(?:you|to))*\s+"
                + en_modifiers + r"(?:resume|continue|start|restart|search|find|look|recommend)\b", polarity_scope, re.IGNORECASE)
            or re.search(r"(?:不要|别|不用|不需要|先不|不再)\s*" + zh_modifiers
                + r"(?:继续|恢复|解除|开始|重新|接着|按|按照|用|依照)", polarity_scope)
            or re.search(r"(?:不要|别|不用|不需要|先不|不再)[^，,。；;\n]{0,5}(?:找|搜|筛|匹配|推荐|比较|挑)", polarity_scope)):
        return False
    if source_consultation_requested(quote) and not re.search(r"找房|搜索|筛选|匹配|推荐", quote):
        return False
    if re.search(r'解除[^，,。；;]{0,8}暂停|恢复[^，,。；;]{0,8}比较', quote):
        # Do not clip a current-looking reversal out of a past/declarative or
        # negated carrier. The complete original clause must itself be control.
        return rental_search_control(scope) == 'resume'
    # 查房 is an action alias, not permission by its mere occurrence (e.g.
    # 我已经查房了). Require the closed request/permission predicate above.
    return rental_search_control(quote) == "resume" or bool(re.search(r"找|搜|筛选|匹配|推荐|挑房|挑选房", quote))


@dataclass(frozen=True)
class OwnedResponseGoal:
    kind: Literal['selection_rationale', 'material_next_question']
    quote: str
    start: int
    end: int


@dataclass(frozen=True)
class OwnedPresentationAct:
    """An original current communication act, never execution/needs authority."""
    quote: str
    start: int
    end: int
    visible_text: str


def owned_presentation_acts(message):
    """Separate factual presentation purpose from execution admission.

    Reuse original quotation/attribution/conditional boundaries. An explicit
    polite request marker owns a response verb even when bounded neutral manner
    words intervene; manner is not a growing permission-word list. Denial and
    reported/future operators apply to the original scope, not a clipped verb.
    Comma continuations belong to the act until a distinct response act begins.
    No result of this function authorizes a write, read, discovery or route.
    """
    masked = _mask_quoted_scopes(message)
    verb = re.compile(r'说明|說明|解释|解釋|说清楚|說清楚|告诉我|告訴我|回答|比较|比較|对比|核对|核查|'
        r'\b(?:explain|clarify|answer|compare|check|describe)\b|\btell\s+me\b', re.IGNORECASE)
    polite = re.compile(r'^\s*(?:请|請|麻烦|麻煩|能否|可否|帮我|幫我|给我|給我|'
        r'please\b|can you\b|could you\b|would you\b|I would like you to\b)', re.IGNORECASE)
    denied = re.compile(r'不要|不用|不需要|无需|不再|暂不|暫不|先不|別|别|不想|不是(?:要|让|在问)|并非|'
        r'\b(?:not|never|don\x27t|do not|no need to|not asking|cannot|can\x27t|unable to)\b', re.IGNORECASE)
    conditional = re.compile(r'假设|假設|假如|如果|要是|比如|例如|以后|以後|'
        r'\b(?:if|suppose|hypothetically|example|later)\b', re.IGNORECASE)
    acts = []
    for sentence in re.finditer(r'[^。；;.!！？?\n]+[?？]?', masked):
        scope = sentence.group()
        clauses = list(re.finditer(r'[^，,]+', scope))
        for index, clause in enumerate(clauses):
            local = clause.group()
            absolute = sentence.start() + clause.start()
            raw = message[absolute:absolute + len(local)]
            match = verb.search(local)
            # Existing actual questions retain their shared ownership fences,
            # including a real question ABOUT a hypothetical (not execution).
            shared = valid_response_request_quote(raw, message)
            if not shared:
                if match is None:
                    continue
                prefix = local[:match.start()]
                before = scope[:clause.start()]
                if (not polite.search(local) or len(prefix) > 48 or denied.search(prefix)
                        or has_reported_speech(before + prefix)
                        or conditional.search(before + prefix)
                        or re.search(r'转述|轉述|例句|\b(?:quoting|reported)\b', before + prefix, re.IGNORECASE)):
                    continue
            end = clause.end()
            for continuation in clauses[index + 1:]:
                value = continuation.group()
                next_verb = verb.search(value)
                if next_verb and (polite.search(value) or denied.search(value[:next_verb.start()])):
                    break
                end = continuation.end()
            start = absolute + len(local) - len(local.lstrip())
            end += sentence.start()
            visible = masked[start:end].strip()
            quote = message[start:start + len(visible)]
            if visible:
                acts.append(OwnedPresentationAct(quote, start, start + len(quote), visible))
    return tuple(dict.fromkeys(acts))


def rationale_request_goal(message):
    """An owned explanation goal, not needs extraction or execution authority.

    The optional model-supplied response quote cannot erase an actual user
    question. Reuse original occurrence/polarity/attribution admission rather
    than treating any mention of reasons as a request.
    """
    for clause in re.finditer(r'[^，,。；;.!！?？\n]+[?？]?', message):
        quote = clause.group().strip()
        if (re.search(r'为什么|為什麼|为何|為何|理由|依据|依據|取舍|取捨|'
                r'\b(?:why|reasons?|rationale|grounds|worth|basis)\b', quote, re.IGNORECASE)
                and re.search(r'保留|留下|选择|選擇|不选|不選|推荐|推薦|适合|適合|值得|'
                    r'这套|這套|这间|這間|房间|房間|房源|'
                    r'\b(?:retain(?:ed|ing)?|keep(?:ing)?|kept|rooms?|listings?|options?|'
                    r'recommend\w*|worth|best|choos\w*|chosen|choices?|suitable|better|other one)\b',
                    quote, re.IGNORECASE)
                and valid_response_request_quote(quote, message)):
            start = clause.start() + len(clause.group()) - len(clause.group().lstrip())
            return OwnedResponseGoal('selection_rationale', quote, start, start + len(quote))
    return None


def material_question_request_goal(message):
    """An owned ask-me-next speech act, never source fact/write authority."""
    for clause in re.finditer(r'[^，,。；;.!！?？\n]+[?？]?', message):
        quote = clause.group().strip()
        if (re.search(r'(?:问我|問我)[^。；;!?？！\n]*(?:问题|問題)|'
                r'\bask\s+(?:me|us)\b[^.!?\n]*\bquestions?\b', quote, re.IGNORECASE)
                and valid_response_request_quote(quote, message)):
            start = clause.start() + len(clause.group()) - len(clause.group().lstrip())
            return OwnedResponseGoal('material_next_question', quote, start, start + len(quote))
    return None


def owned_rationale_requested(message):
    return rationale_request_goal(message) is not None


def explicit_more_options(message):
    """Read-coverage control only; never adds or relaxes a housing condition."""
    if re.search(r"不要更多|不用更多|不需要更多|(?:不要|不用|不需要|不)(?:再)?(?:找|看|给我).{0,3}(?:其他|别的)|no more|don't.{0,10}more", message, re.IGNORECASE):
        return False
    actual_more = re.search(r"还有其他|还有别的|再看看|下一批|下一页|继续翻|(?:给|找|看).{0,5}(?:其他|别的)(?:新)?(?:选择|选项|房源|房间|单间|广告)?|more (?:options|homes|listings)|other (?:options|homes|listings)|next (?:page|batch)", message, re.IGNORECASE)
    avoid_repetition = re.search(r"别只重复|(?:不要|别|不再)(?:再|只)?重复|\b(?:do not|don't)\s+(?:just\s+)?repeat\b", message, re.IGNORECASE)
    return bool(actual_more or avoid_repetition and not owned_rationale_requested(message))


def continued_comparison_requested(message):
    """An owned outstanding comparison act, independent of a saved delta.

    This is not a needs extractor or authority to override execution controls.
    Source-only comparisons keep their separate existing read-only contract.
    """
    from api.domain.rental_selection import affirmative_request_clauses
    if rental_search_control(message) == 'pause' or existing_source_comparison_requested(message):
        return False
    clauses = tuple(affirmative_request_clauses(message))
    if any(re.search(r'(?:不|不要|不用|无需|先不)(?:再|重新)?(?:找新房|找新(?:的)?|搜索|找房|重查路线|重算通勤)|'
            r'(?:只|仅)(?:看|读|对照|比较|对比)[^，,。；;]{0,40}(?:原文|原广告|广告例子)|'
            r'\b(?:no new search|do not search|no rerout|do not recalculate|source[- ]only)\b',
            clause, re.IGNORECASE) for clause, _ in clauses):
        return False  # No automatic personal work closure under read-only controls.
    for clause, _ in clauses:
        if re.search(r'不要|不用|不需要|别|不想|并非|不是|\b(?:not|never|don\x27t)\b', clause, re.IGNORECASE):
            continue
        if re.search(r'(?:继续|接着|进一步)(?:按[^，,。；;]{0,60})?(?:比较|对比)|'
                r'\b(?:continue|keep)\s+(?:comparing|the comparison|comparing the options)\b',
                clause, re.IGNORECASE):
            return True
    return False


def explicit_no_requirement_update(message):
    """Current communication control, not a field/needs interpretation."""
    from api.domain.rental_selection import affirmative_request_clauses
    return any(re.fullmatch(
        r"\s*(?:(?:请|先|暂时|现在|这次|这轮|我|please)\s*)*"
        r"(?:(?:不|不要|不用|无需)(?:再)?(?:修改|更改|改变|更新)(?:我的|我们)?(?:找房条件|租房需求|需求|条件)|"
        r"(?:don't|do not)\s+(?:change|update|modify)\s+(?:(?:my|our|the)\s+)?(?:housing\s+)?(?:requirements|preferences))"
        r"\s*(?:了|吧|please)?\s*", clause, re.IGNORECASE)
        for clause, _ in affirmative_request_clauses(message))


@dataclass(frozen=True)
class ExistingSourceComparisonGoal:
    quote: str
    reference_text: str
    aspects_text: str = ''
    count_text: str | None = None
    unresolved_addition: bool = False


def existing_source_comparison_goal(message, *, typed_owned_scope=False):
    """Separate owned comparison, displayed-set selector and inert aspects.

    This is read-only permission, not selection, discovery or route authority.
    A complete selector precedes any aspect suffix; aspect words cannot supply
    another source identity. Original full-sentence attribution remains intact.
    """
    from api.domain.rental_selection import affirmative_request_clauses
    clauses = tuple(clause.strip() for clause, _ in affirmative_request_clauses(message))
    text = '。'.join(clauses)
    no_search = re.search(r'(?:不|不要|不用|无需)(?:再|重新)?(?:找新房|找新(?:的)?|搜索|找房)|no new search|do not search', text, re.IGNORECASE)
    no_route = re.search(r'(?:也)?(?:不|不要|不用|无需)(?:再|重新|重)?(?:算|查|核查|计算)(?:通勤|路线|路)|no rerout|do not recalculate', text, re.IGNORECASE)
    anchor = r'刚才|之前|已展示|已显示|已经看过|看过|(?:上一|前一)(?:条|轮)(?:回答|回复)?|already shown|previously shown|(?:last|previous) (?:answer|reply)'
    if typed_owned_scope:
        anchor += r'|本轮实际查到'
    additions = bool(re.search(r'另(?:外)?(?:那|这|一|第[一二两三四五六七八九十\d]+)?(?:套|条|间)|(?:和|以及|及|再|把)[^。；;]{0,12}第[一二两三四五六七八九十\d]+(?:套|条|间)|(?:再|也)[^。；;]{0,30}(?:放进来|加进来|加入)|\b(?:another|additional)\s+(?:one|listing|source|room)\b', text, re.IGNORECASE))
    for clause in clauses:
        act = re.search(r'比较|对比|\bcompare\b', clause, re.IGNORECASE)
        prior = re.search(anchor, clause, re.IGNORECASE)
        if (act is None or prior is None or has_reported_speech(clause)
                or re.search(r'(?:不要|不用|别|不需要|不想|不)(?:(?:再|只|仅|就|继续)\s*)*(?:比较|对比)|\b(?:do not|don\x27t|never|not)\s+(?:only\s+|just\s+)?compare\b', clause, re.IGNORECASE)
                or re.search(r'我(?:已(?:经)?)?比较过|\bI (?:have )?compared\b', clause, re.IGNORECASE)):
            continue
        # A comparison mention in a declaration/report is not an imperative.
        # Only the original request lead (or source-topic preposition for a
        # postposed act) owns the selector; no aspect vocabulary is authority.
        lead = clause[:min(act.start(), prior.start())]
        request_lead = (r'(?:(?:请|請|先|只|仅|僅|就|帮我|給我|给我|现在|这次|这轮|我想|我要|'
            r'针对|关于|继续|再|please|only|just|first|now|can you|could you|'
            r'I want to|I would like you to)\s*)*'
            r'(?:(?:按|按照|用|依照)(?:这(?:个)?|当前|现有|已保存|已确认)(?:的)?'
            r'(?:软|硬)?(?:偏好|条件|要求))?\s*')
        if typed_owned_scope and lead.rstrip().endswith('把'):
            lead = lead.rstrip()[:-1]
        if not re.fullmatch(request_lead, lead, re.IGNORECASE):
            continue
        exclusive = bool(re.search(r'(?:只|仅|就)(?:比较|对比)|^\s*(?:请|先)?就(?:刚才|之前|已展示|已显示)|\b(?:only|just)\s+compare\b', clause, re.IGNORECASE))
        if not typed_owned_scope and not (no_search and no_route or rental_search_control(message) == 'pause' and exclusive):
            continue
        # Both "compare [shown pair] [aspects]" and "[shown pair]'s
        # [aspects] compare" preserve the same contiguous reference proof.
        body = clause[prior.start():] if act.start() < prior.start() else clause[prior.start():act.start()]
        if typed_owned_scope:
            body = re.sub(r'放在一起\s*$', '', body).strip()
        counted = re.compile(r'(?<![第零一二两三四五六七八九十百\d])(?P<count>[两二三一\d]+)\s*(?:套|条|间)').search(
            body, prior.end() - prior.start())
        if counted:
            reference = body[:counted.end()]
            aspects = body[counted.end():].strip(' 的')
            return ExistingSourceComparisonGoal(clause, reference, aspects, counted['count'], additions)
        return ExistingSourceComparisonGoal(clause, body.strip(), unresolved_addition=additions)
    return None


def existing_source_comparison_requested(message):
    return existing_source_comparison_goal(message) is not None

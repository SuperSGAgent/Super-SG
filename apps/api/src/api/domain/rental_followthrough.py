"""Rental-owned control evidence, not a user-message intent/field router."""
import re


def explicit_save_only(quote, message):
    if not quote or quote not in message:
        return False
    # Only validate the model's explicit control proposal. Ordinary condition
    # answers cannot authorize stopping the existing task.
    if re.search(r"不要只|别只|不只是|不能只|do not just|don't just", message, re.IGNORECASE):
        return False
    return bool(re.search(
        r"只(?:帮我)?(?:记下|记录|保存|修改|更新)|(?:暂时?|先)?(?:不要|不需要|不用|别|不)(?:再|继续)?(?:帮我|替我)?(?:找房|搜房|搜索|查房|找|搜|查|比较)|\bjust\s+(?:save|record|update)\b|\b(?:save|record|update)\b.{0,30}\bonly\b|\bonly\b.{0,30}\b(?:save|record|update)\b|\b(?:don't|do not|no)\s+search\b",
        quote, re.IGNORECASE))


def rental_search_control(message):
    """Current explicit execution control, never a semantic needs extractor.

    Do not require a model to repeat a user's prohibition in a tool argument.
    Questions, examples and conditional consequences are not commands. A pause
    wins over a conflicting resume in the same turn; reset remains typed.
    """
    resume = False
    lead = r"^(?:(?:请|麻烦|我想|我要|我|先|暂时|现在|这轮|这次|目前|然后|接着|但是|但|不过|还是|but|please|for now)\s*)*"
    stop = r"(?:暂停(?:一下)?(?:找房|搜索|比较)?|(?:不要|不用|不需要|别|不)(?:再|继续)?(?:帮我|替我)?(?:找房|搜房|搜索|查房|找|搜|查|比较))"
    tail = r"(?:了|吧|啊|哦|一下|现在|这轮|\s+now|\s+this turn|\s+please)?\s*$"
    for clause in re.split(r"[，,。；;\n]", message):
        clause = clause.strip().rstrip(".!！")
        if re.search(r"假设|如果|比如|例如|是否|为什么|什么意思|[?？]|\b(?:if|suppose|example|whether|should)\b", clause, re.IGNORECASE):
            continue
        pause = (re.search(lead + stop + tail, clause, re.IGNORECASE)
                 or re.search(lead + r"(?:只(?:帮我)?(?:记下|记录|保存)|(?:don't|do not|no)\s+search(?:\s+now)?$|just\s+(?:save|record)\b|(?:save|record)\s+only\b)", clause, re.IGNORECASE))
        if pause and not re.search(r"不要只|别只|不只是|不能只|do not just|don't just", clause, re.IGNORECASE):
            return "pause"
        if (re.search(lead + r"(?:继续|恢复)(?:按|用|依照|按照).{1,80}(?:找(?:房)?|搜索|匹配|比较|筛选)" + tail, clause)
                and not re.search(r"(?:不要|别|不用|不需要|不再)(?:继续)?(?:找|搜|查|比较|匹配)", clause)):
            resume = True
        if re.search(lead + r"(?:继续(?:找房|搜索|帮我找)?(?:$|\s)|继续(?:找房|搜索|帮我找)|恢复(?:找房|搜索)|再(?:帮我|替我)?(?:找房|搜索)|重新(?:找房|搜索|匹配)|开始(?:帮我)?(?:找房|搜索)|(?:resume|continue)(?:\s+searching)?\b|start\s+(?:searching|looking)\b)", clause, re.IGNORECASE):
            resume = True
    return "resume" if resume else None


def source_consultation_requested(message):
    """Permission for bounded old-source reads, not new discovery or routes."""
    for clause in re.split(r"[。；;\n]", message):
        if re.search(r"假设|如果|比如|例如", clause):
            continue
        if re.search(r"(?:不要|不用|别|不需要)(?:再)?(?:读|读取|核对|核查|查看|对照)", clause):
            continue
        if (re.search(r"核对|核查|查看|读取|看看|对照|解释|说明", clause)
                and re.search(r"原文|原始(?:广告|记录)|广告(?:的)?(?:原话|内容|做饭限制|入住限制)|(?:旧|刚才(?:那条|的)?|之前(?:那条|的)?)(?:广告|房源)|记录(?:的|里的)?(?:价格|标价)|报价(?:来源|依据)", clause)):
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
    start = message.index(quote)
    left = max((message.rfind(p, 0, start) for p in "，,。；;\n"), default=-1) + 1
    ends = [i for p in "，,。；;\n" if (i := message.find(p, start)) >= 0]
    scope = message[left:min(ends) if ends else len(message)]
    if re.search(r"假设|如果|比如|例如|是否|为什么|[?？]|\b(?:if|suppose|example|whether|why|should)\b", scope, re.IGNORECASE):
        return False
    if re.search(r"\b(?:do not|don't|never|not(?: to)?)\s+(?:resume|continue|start|restart|search|find|look|recommend|compare)\b", scope, re.IGNORECASE):
        return False
    polarity_scope = re.sub(r"不要只|别只|不只是|不能只", "", scope)
    if (re.search(r"(?:不要|别|不用|不需要|先不|不再)\s*(?:继续|恢复|开始|重新|接着|按|按照|用|依照)", polarity_scope)
            or re.search(r"(?:不要|别|不用|不需要|先不|不再)[^，,。；;\n]{0,5}(?:找|搜|筛|匹配|推荐|比较|挑)", polarity_scope)):
        return False
    if source_consultation_requested(quote) and not re.search(r"找房|搜索|筛选|匹配|推荐", quote):
        return False
    return rental_search_control(quote) == "resume" or bool(re.search(r"找|搜|筛选|匹配|推荐|挑房|挑选房", quote))


def explicit_more_options(message):
    """Read-coverage control only; never adds or relaxes a housing condition."""
    if re.search(r"不要更多|不用更多|不需要更多|(?:不要|不用|不需要|不)(?:再)?(?:找|看|给我).{0,3}(?:其他|别的)|no more|don't.{0,10}more", message, re.IGNORECASE):
        return False
    return bool(re.search(r"还有其他|还有别的|再看看|下一批|下一页|继续翻|别只重复|(?:不要|别|不再)(?:再|只)?重复|(?:给|找|看).{0,5}(?:其他|别的)(?:新)?(?:选择|选项|房源|房间|单间|广告)?|more (?:options|homes|listings)|other (?:options|homes|listings)|next (?:page|batch)", message, re.IGNORECASE))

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
        if (re.search(lead + r"继续(?:按|用|依照|按照).{1,80}(?:找(?:房)?|搜索|匹配|比较)" + tail, clause)
                and not re.search(r"(?:不要|别|不用|不需要|不再)(?:继续)?(?:找|搜|查|比较|匹配)", clause)):
            resume = True
        if re.search(lead + r"(?:继续(?:找房|搜索|帮我找)?(?:$|\s)|继续(?:找房|搜索|帮我找)|恢复(?:找房|搜索)|再(?:帮我|替我)?(?:找房|搜索)|重新(?:找房|搜索|匹配)|开始(?:帮我)?(?:找房|搜索)|(?:resume|continue)(?:\s+searching)?\b|start\s+(?:searching|looking)\b)", clause, re.IGNORECASE):
            resume = True
    return "resume" if resume else None


def explicit_more_options(message):
    """Read-coverage control only; never adds or relaxes a housing condition."""
    if re.search(r"不要更多|不用更多|不需要更多|no more|don't.{0,10}more", message, re.IGNORECASE):
        return False
    return bool(re.search(r"还有其他|还有别的|再看看|下一批|下一页|继续翻|别只重复|不要重复|more (?:options|homes|listings)|other (?:options|homes|listings)|next (?:page|batch)", message, re.IGNORECASE))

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
        r"只(?:帮我)?(?:记下|记录|保存|修改|更新)|先(?:记下|记录|保存)|(?:暂时?|先)(?:不|不用|别)(?:找|搜|查|比较)|(?:不用|不要|不需要|别)(?:找房|搜房|搜索|查房)|\bjust\s+(?:save|record|update)\b|\b(?:save|record|update)\b.{0,30}\bonly\b|\bonly\b.{0,30}\b(?:save|record|update)\b|\b(?:don't|do not|no)\s+search\b",
        quote, re.IGNORECASE))

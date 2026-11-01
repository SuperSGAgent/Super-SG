"""Authoritative saved/unsaved communication after ordinary model review."""
from api.domain.conversation_language import chinese_response
from api.domain.rental_readiness import intake_reply, rental_readiness
from api.services.requirement_receipts import has_saved_delta, requirement_receipt


def unresolved_update_receipt(tools, obligation):
    receipt = requirement_receipt(tools)
    if chinese_response(tools):
        status = ('本轮另有修改尚未应用；' if has_saved_delta(tools) else '本轮修改尚未保存；')
        text = receipt.reply + status + '未确认的修改不会当作已保存的需求。这里只保留了已通过验证的条件；原始输入已保留，不会把未应用的修改当作已保存或据此推荐。'
    else:
        status = (' Other proposed changes were not applied.' if has_saved_delta(tools)
            else ' This turn’s proposed changes were not saved.')
        text = receipt.reply + status + ' Only independently validated requirements are retained. The original input is retained; unapplied changes are not saved facts or recommendation authority.'
    from api.domain.rental_followthrough import source_consultation_requested
    policy = rental_readiness(tools.state, tools.message)
    if (has_saved_delta(tools) and not policy.ready and not policy.explicit_browsing
            and policy.missing_fields[0].value not in {target.field for target in obligation.unresolved}
            and not source_consultation_requested(tools.message) and not getattr(tools, 'search_paused', False)):
        text += ' ' + intake_reply(policy, chinese=chinese_response(tools))
    return receipt.model_copy(update={'reply': text})

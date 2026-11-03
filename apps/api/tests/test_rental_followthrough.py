from api.domain.rental_followthrough import explicit_save_only


def test_save_and_stop_composes_without_granting_save_or_resume():
    from api.domain.rental_followthrough import rental_search_control, valid_pause_quote
    quote = '先保存这些条件并暂停找房'
    message = quote + '，通勤时间暂不计算。'
    assert rental_search_control(message) == 'pause'
    assert valid_pause_quote(quote, message)
    for prefix in ('如果需要，', '他说：', '不要', '假设'):
        assert not valid_pause_quote(quote, prefix + message)
    assert not valid_pause_quote(quote, '“' + quote + '”是什么意思？')
    for tail in ('恢复找房', '查询房源', '暂停找房但明天自动恢复'):
        text = '先保存这些条件并' + tail
        assert rental_search_control(text) != 'pause'


def test_qualified_resume_keeps_its_current_owned_scope():
    from api.domain.rental_followthrough import valid_resume_quote
    quote = '并恢复按这些条件查询房源'
    assert valid_resume_quote(quote, '实际预算现在改为每月1700新币，' + quote + '。')
    for prefix in ('不要', '如果需要，', '他说：', '我没有同意'):
        assert not valid_resume_quote(quote, prefix + quote + '。')
    assert not valid_resume_quote(quote, '“' + quote + '”是什么意思？')
    assert not valid_resume_quote(quote, quote + '，但先暂停找房。')


def test_control_is_grounded_in_command_not_model_quote_or_incidental_word():
    from api.domain.rental_followthrough import rental_search_control
    for message in ['先暂停找房，把预算调到1450，别重新搜索。', '只保存预算', 'please do not search', '先暂停']:
        assert rental_search_control(message) == 'pause'
    for message in ['继续，用1450再找', '现在开始帮我找房', '请继续找房', '不要暂停，继续找房', '先记下预算，然后继续找房',
                    '继续按刚才两位女生同住的条件找', '继续用之前的预算再找房', '请继续按照不要与屋主同住的条件搜索']:
        assert rental_search_control(message) == 'resume'
    for message in ['如果不合适就不要找房了', '“先不找房”是什么意思？', '是否要暂停找房？', '不需要做饭', '11月中入住',
                    '不要找便宜的房子', '先别比较价格', '不要搜索太远的房源', '只修改预算']:
        assert rental_search_control(message) is None
    assert rental_search_control('继续按原方案聊但不要找房') is None
    assert rental_search_control('继续按原条件找，但是先暂停找房') == 'pause'
    assert rental_search_control('暂停，核对已展示广告：哪些是明确双人总月租，哪些水电另计？') == 'pause'
    assert rental_search_control('如果不合适，暂停，哪些费用另计？') is None


def test_only_grounded_explicit_control_can_pause_not_condition_answers():
    for text in ['先不找房','暂时不用找房','只记录预算','先别搜房','不需要找房','先不要继续找房','暂时不用再帮我搜索','save only','just save','do not search now']:
        assert explicit_save_only(text,text)
    for text in ['偶尔小煮，也可以接受不做饭','11月中入住','预算1500','先记下预算，然后继续找房','不要只记下，继续找房']:
        assert not explicit_save_only(text,text)
    assert not explicit_save_only('先不找房','偶尔小煮')


def test_shared_affirmative_pause_and_save_proposal_accept_continued_pause():
    from api.domain.rental_followthrough import rental_search_control
    for message in ['保持暂停', '继续暂停', '不找新房', '继续暂停，不找新房，不重新算通勤。',
                    'keep paused', 'please keep search paused', '保持暂停，只比较刚才两套。']:
        assert rental_search_control(message) == 'pause'
        quote = message.split('，')[0].split('。')[0]
        assert explicit_save_only(quote, message)
    for message in ['“保持暂停”', '如果需要，保持暂停', '他说，保持暂停', '保持暂停是什么意思？',
                    '不要保持暂停', '不要继续暂停，恢复找房', 'if needed, keep paused',
                    'someone said keep paused', 'keep paused?', '不是不找新房', '继续找新房']:
        assert rental_search_control(message) != 'pause'
        assert not explicit_save_only(message, message)

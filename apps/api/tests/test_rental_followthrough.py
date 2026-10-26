from api.domain.rental_followthrough import explicit_save_only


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


def test_only_grounded_explicit_control_can_pause_not_condition_answers():
    for text in ['先不找房','暂时不用找房','只记录预算','先别搜房','不需要找房','先不要继续找房','暂时不用再帮我搜索','save only','just save','do not search now']:
        assert explicit_save_only(text,text)
    for text in ['偶尔小煮，也可以接受不做饭','11月中入住','预算1500','先记下预算，然后继续找房','不要只记下，继续找房']:
        assert not explicit_save_only(text,text)
    assert not explicit_save_only('先不找房','偶尔小煮')

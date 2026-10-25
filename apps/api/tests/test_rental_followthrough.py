from api.domain.rental_followthrough import explicit_save_only


def test_only_grounded_explicit_control_can_pause_not_condition_answers():
    for text in ['先不找房','暂时不用找房','只记录预算','先别搜房','不需要找房','save only','just save','do not search now']:
        assert explicit_save_only(text,text)
    for text in ['偶尔小煮，也可以接受不做饭','11月中入住','预算1500','不要只记下，继续找房']:
        assert not explicit_save_only(text,text)
    assert not explicit_save_only('先不找房','偶尔小煮')

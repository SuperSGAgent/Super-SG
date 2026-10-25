from datetime import UTC, datetime, timedelta

import pytest

from api.platform.continuation import (
    PendingInput,
    validate_adoption,
    values_fingerprint,
)


def pending():
    return PendingInput(source_message_id='original',message='原始输入',reported_at=datetime.now(UTC),
        accepted_values_fingerprint=values_fingerprint([]),source_sequence=1,expected_revision=2)


def test_explicit_consent_only_and_no_business_language_in_generic_contract():
    p=pending()
    for msg in ['继续','continue','重试','继续。','please resume!']:
        assert validate_adoption(p,source_id='original',confirmation=msg,message=msg,
            revision=2,values=[],now=datetime.now(UTC)) is p
    for msg in ['不要继续','继续，但预算改成1200','continue but change it','假设继续']:
        with pytest.raises(ValueError):validate_adoption(p,source_id='original',confirmation=msg,message=msg,revision=2,values=[],now=datetime.now(UTC))


@pytest.mark.parametrize('kwargs',[{'source_id':'foreign'}, {'revision':3}, {'values':[{'value':1200}]}, {'now':datetime.now(UTC)+timedelta(days=2)}])
def test_stale_revision_values_foreign_source_and_expiry_reject(kwargs):
    args={'source_id':'original','confirmation':'继续','message':'继续','revision':2,'values':[],'now':datetime.now(UTC)};args.update(kwargs)
    with pytest.raises(ValueError):validate_adoption(pending(),**args)

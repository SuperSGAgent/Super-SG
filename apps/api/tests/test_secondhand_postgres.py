"""Independent catalog, quote basis, ownership and AI read-only boundaries."""

from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import sessionmaker
from test_bounded_workflows import postgres_engine

from api.domain.secondhand import (
    BuyerState,
    ProductAnswer,
    ProductImport,
    ProductSearch,
)
from api.modules.secondhand import SecondhandAdapter, secondhand_module
from api.persistence.models import SecondhandProduct
from api.platform.workflow_contracts import UnknownToolError, WorkflowPhase
from api.services.secondhand import (
    comparable_quote,
    current_product,
    import_product,
    search_products,
)

__all__ = ["postgres_engine"]


@pytest.fixture
def catalog(postgres_engine):
    factory = sessionmaker(postgres_engine, expire_on_commit=False)
    owner = str(uuid4())
    with factory.begin() as session:
        rows = []
        for i, price, basis, quantity in [(0, 80, "item", 2), (1, 120, "item", 1), (2, 60, "bundle", 2), (3, None, "unknown", None), (4, 300, "item", 1)]:
            request = ProductImport(source_id=str(i), title=f"[TEST ONLY]办公椅{i}", category="chair",
                description="隔离测试数据，不是真实在售商品", asking_price_sgd=price, price_basis=basis,
                offered_quantity=quantity, source_quote="隔离测试卖家原文", condition="good")
            rows.append(import_product(session, owner=owner, request=request))
        import_product(session, owner="other-" + owner, request=ProductImport(source_id="foreign", title="外国账号商品", source_quote="test", category="chair", asking_price_sgd=1, price_basis="item"))
    return SimpleNamespace(factory=factory, owner=owner, rows=rows)


def test_private_paged_search_quote_basis_and_requested_quantity(catalog):
    c = catalog
    state = BuyerState(query="办公椅", category="chair", max_price_sgd=100)
    with c.factory() as session:
        result = search_products(session, owner=c.owner, state=state, offset=0, limit=2)
        assert result["total"] == 3 and result["next_offset"] == 2
        assert result["products"][0]["product_id"] == c.rows[0]["product_id"]
        assert result["products"][0]["comparable_requested_total_sgd"] == "80.00"
        rest = search_products(session, owner=c.owner, state=state, offset=2, limit=2)
        assert len(rest["products"]) == 1
        all_rows = [*result["products"], *rest["products"]]
        assert all(p["title"].startswith("[TEST ONLY]") for p in all_rows)
        assert next(p for p in all_rows if p["price_basis"] == "bundle")["comparable_requested_total_sgd"] is None
        doubled = search_products(session, owner=c.owner, state=state.model_copy(update={"quantity": 2, "max_price_sgd": Decimal(170)}), offset=0, limit=12)
        assert {p["product_id"] for p in doubled["products"]} == {c.rows[i]["product_id"] for i in (0, 2, 3)}
        assert comparable_quote(c.rows[0], 2) == 160
        assert comparable_quote(c.rows[2], 1) is None


def test_import_source_idempotency_and_foreign_reads_do_not_leak(catalog):
    c = catalog
    with c.factory.begin() as session:
        request = ProductImport(source_id="same", title="repeat", source_quote="original")
        first = import_product(session, owner=c.owner, request=request)
        assert import_product(session, owner=c.owner, request=request)["product_id"] == first["product_id"]
        with pytest.raises(ValueError, match="DIFFERENT_EVIDENCE"):
            import_product(session, owner=c.owner, request=request.model_copy(update={"title": "changed"}))
        with pytest.raises(ValueError, match="NOT_CURRENT_OR_NOT_OWNED"):
            current_product(session, owner="other", product_id=UUID(first["product_id"]))


def test_old_version_or_withdrawn_product_cannot_be_recommended(catalog):
    c = catalog
    with c.factory.begin() as session:
        row = session.get(SecondhandProduct, UUID(c.rows[0]["product_id"]))
        row.status = "withdrawn"
        row.version += 1
    with c.factory() as session, pytest.raises(ValueError, match="NOT_CURRENT"):
        current_product(session, owner=c.owner, product_id=UUID(c.rows[0]["product_id"]), version=1)


def test_model_cannot_import_and_source_bound_renderer_does_not_invent_prices(catalog):
    module = secondhand_module()
    with pytest.raises(UnknownToolError):
        module.tools.validate(name="products.import", phase=WorkflowPhase.VALIDATING,
            permissions={"secondhand:read", "admin:data"}, parameters={})
    c = catalog
    adapter = SecondhandAdapter(state=BuyerState(category="chair", max_price_sgd=100).model_dump(), message="找椅子", history=[])
    with c.factory() as session:
        result = adapter.execute(ProductSearch(tool="products.search"), {}, session=session,
            user_id=c.owner, task_id=uuid4(), revision=0, state_fence=lambda *args: None)
    adapter.record("source-1", result)
    key = result["products"][0]["product_id"]
    reply = adapter.validate_final(ProductAnswer(intent="results", segments=[
        {"kind": "products", "source": "source-1", "product_ids": [key]}])).reply
    assert "S$80.00/件" in reply and "是否仍在售" in reply
    with pytest.raises(ValueError, match="PRICE_USE_BOUND"):
        adapter.validate_final(ProductAnswer(segments=[{"kind": "text", "text": "只要S$999"}]))
    with pytest.raises(ValueError, match="SELECTION_NOT_OBSERVED"):
        adapter.validate_final(ProductAnswer(intent="results", segments=[
            {"kind": "products", "source": "source-1", "product_ids": [str(uuid4())]}]))


def test_commit_fence_rejects_withdrawal_after_model_selected_offer(catalog):
    c = catalog
    adapter = SecondhandAdapter(state=BuyerState(category="chair").model_dump(), message="找椅子", history=[])
    with c.factory() as session:
        result = adapter.execute(ProductSearch(tool="products.search"), {}, session=session,
            user_id=c.owner, task_id=uuid4(), revision=0, state_fence=lambda *args: None)
    adapter.record("source-1", result)
    key = result["products"][0]["product_id"]
    adapter.validate_final(ProductAnswer(intent="results", segments=[
        {"kind": "products", "source": "source-1", "product_ids": [key]}]))
    with c.factory.begin() as session:
        product = session.get(SecondhandProduct, UUID(key))
        product.status = "withdrawn"
        product.version += 1
    with c.factory() as session, pytest.raises(ValueError, match="NOT_CURRENT"):
        adapter.validate_commit(session=session, user_id=c.owner)


def test_catalog_import_is_admin_scoped_not_an_agent_or_public_publish_route(catalog, monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import app
    from api.routes import secondhand as routes
    from api.security.auth import AuthenticatedPrincipal, verify_access_token
    c = catalog
    monkeypatch.setattr(routes, "SessionFactory", c.factory)
    app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(c.owner, {"role": "authenticated"})
    try:
        client = TestClient(app)
        body = {"source_id": "admin-route", "title": "[TEST ONLY] table", "source_quote": "隔离测试"}
        assert client.post("/api/v1/secondhand/catalog/import", json=body).status_code == 403
        app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(c.owner, {"role": "authenticated", "permissions": ["admin:data"]})
        created = client.post("/api/v1/secondhand/catalog/import", json=body)
        assert created.status_code == 201
        assert client.post("/api/v1/secondhand/catalog/import", json=body).json()["product_id"] == created.json()["product_id"]
        app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal("foreign-admin", {"role": "authenticated", "permissions": ["admin:data"]})
        result = client.patch("/api/v1/secondhand/catalog/" + created.json()["product_id"], json={"status": "withdrawn", "expected_version": 1})
        assert result.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_readonly_price_scenario_does_not_raise_accepted_buyer_budget(catalog):
    from api.domain.secondhand import ProductBudgetSegment, ProductOfferSegment
    c = catalog
    text = "如果300能买什么？只是看看，不改预算。"
    adapter = SecondhandAdapter(state=BuyerState(category="chair", max_price_sgd=100).model_dump(), message=text, history=[])
    call = ProductSearch(tool="products.search", exploratory_max_price_sgd=300, exploration_quote=text)
    adapter.parameters(call)
    with c.factory() as session:
        result = adapter.execute(call, {}, session=session, user_id=c.owner, task_id=uuid4(),
                                 revision=0, state_fence=lambda *args: None)
    assert adapter.state.max_price_sgd == 100
    expensive = next(p for p in result["products"] if p["asking_price_sgd"] == "300.00")
    assert expensive["over_accepted_budget"]
    adapter.record("source-1", result)
    answer = adapter.validate_final(ProductAnswer(intent="results", segments=[
        ProductBudgetSegment(kind="budget", discussion_price_sgd=300, evidence_quote=text),
        ProductOfferSegment(kind="products", source="source-1", product_ids=[expensive["product_id"]])]))
    assert "不改变原预算" in answer.reply and "超出你当前保存的预算" in answer.reply
    assert adapter.state.max_price_sgd == 100
    with pytest.raises(ValueError, match="SOURCE_QUOTE"):
        adapter.parameters(call.model_copy(update={"exploratory_max_price_sgd": Decimal(500)}))


def test_price_segments_have_no_ignored_prose_or_cross_kind_fields():
    from pydantic import ValidationError

    from api.domain.secondhand import ProductAnswer
    accepted = ProductAnswer.model_validate({"segments": [{"kind": "budget"}]})
    assert accepted.segments[0].discussion_price_sgd is None
    for bad in [
        {"kind": "budget", "text": "预算130新币"},
        {"kind": "budget", "source": "source-1"},
        {"kind": "text", "text": "比较", "discussion_price_sgd": 130},
        {"kind": "budget", "discussion_price_sgd": 130},
    ]:
        with pytest.raises(ValidationError):
            ProductAnswer.model_validate({"segments": [bad]})


def test_category_schema_exposes_exact_scope_and_unsupported_fallback():
    from api.domain.secondhand import BuyerUpdateInput, ProductImport
    for model in (BuyerUpdateInput, ProductImport):
        schema = model.model_json_schema()
        assert "work/study desks only" in str(schema)
        assert "other=products outside" in str(schema)
    accepted = BuyerUpdateInput(query="儿童书架", category="other", evidence_quote="找儿童书架")
    assert accepted.query == "儿童书架" and accepted.category == "other"

"""Private source-linked catalog; no scraping, contacts, transactions or publication."""

import hashlib
from decimal import Decimal

from sqlalchemy import and_, case, func, literal, or_, select

from api.persistence.models import SecondhandProduct


def import_product(session, *, owner, request):
    payload = request.model_dump(mode="json")
    digest = hashlib.sha256(request.model_dump_json().encode()).hexdigest()
    existing = session.scalar(select(SecondhandProduct).where(
        SecondhandProduct.owner_user_id == owner, SecondhandProduct.source_id == request.source_id).with_for_update())
    if existing:
        if existing.import_hash != digest:
            raise ValueError("PRODUCT.SOURCE_ID_REUSED_WITH_DIFFERENT_EVIDENCE")
        return product_view(existing)
    row = SecondhandProduct(owner_user_id=owner, import_hash=digest, **payload)
    session.add(row)
    session.flush()
    return product_view(row)


def product_view(row):
    return {"product_id": str(row.id), "version": row.version, "title": row.title,
            "description": row.description, "category": row.category,
            "asking_price_sgd": str(row.asking_price_sgd) if row.asking_price_sgd is not None else None,
            "price_basis": row.price_basis, "offered_quantity": row.offered_quantity,
            "condition": row.condition, "collection_area": row.collection_area,
            "source_url": row.source_url, "source_quote": row.source_quote,
            "authority": "manually_imported_seller_claim_not_verified_current_stock",
            "imported_at": row.created_at.isoformat() if row.created_at else None}


def current_product(session, *, owner, product_id, version=None, lock=False):
    query = select(SecondhandProduct).where(SecondhandProduct.id == product_id,
        SecondhandProduct.owner_user_id == owner, SecondhandProduct.status == "active")
    row = session.scalar(query.with_for_update() if lock else query, execution_options={"populate_existing": True})
    if row is None or (version is not None and row.version != version):
        raise ValueError("PRODUCT.NOT_CURRENT_OR_NOT_OWNED")
    return product_view(row)


def comparable_quote(product, quantity):
    price = product["asking_price_sgd"]
    offered = product["offered_quantity"]
    if price is None or (offered is not None and offered < quantity):
        return None
    if product["price_basis"] == "item":
        return Decimal(price) * quantity
    if product["price_basis"] == "bundle" and offered == quantity:
        return Decimal(price)
    return None


def search_products(session, *, owner, state, offset, limit):
    product = SecondhandProduct
    base = [product.owner_user_id == owner, product.status == "active"]
    owner_count = session.scalar(select(func.count()).select_from(product).where(*base))
    query_match = or_(product.title.icontains(state.query, autoescape=True),
                      product.description.icontains(state.query, autoescape=True)) if state.query else literal(True)
    if state.category is not None:
        base.append(product.category == state.category)
    elif state.query:
        base.append(query_match)
    base.append(or_(product.offered_quantity.is_(None), product.offered_quantity >= state.quantity))
    total = case((product.price_basis == "item", product.asking_price_sgd * state.quantity),
                 (and_(product.price_basis == "bundle", product.offered_quantity == state.quantity), product.asking_price_sgd),
                 else_=None)
    excluded = 0
    if state.max_price_sgd is not None:
        excluded = session.scalar(select(func.count()).select_from(product).where(*base, total > state.max_price_sgd))
        base.append(or_(total.is_(None), total <= state.max_price_sgd))
    count = session.scalar(select(func.count()).select_from(product).where(*base))
    condition_rank = case((product.condition == state.preferred_condition, 0), else_=1) if state.preferred_condition else literal(0)
    rows = session.scalars(select(product).where(*base).order_by(
        query_match.desc(), total.is_(None), condition_rank, total.asc().nulls_last(), product.id)
        .offset(offset).limit(limit)).all()
    products = []
    for row in rows:
        value = product_view(row)
        quoted = comparable_quote(value, state.quantity)
        value.update(comparable_requested_total_sgd=str(quoted) if quoted is not None else None,
                     requested_quantity=state.quantity,
                     budget_evidence="unknown_price_basis" if quoted is None else "advertised_total_only_not_stock_confirmation")
        products.append(value)
    return {"status": "succeeded", "products": products, "total": count,
            "next_offset": offset + len(products) if offset + len(products) < count else None,
            "coverage": {"owner_catalog_rows": owner_count, "excluded_known_over_budget": excluded,
                         "scope": "private_imported_catalog_not_complete_external_market"}}


def render_product(product, *, quantity, include_details=False):
    price = product["asking_price_sgd"]
    if price is None:
        quote = "价格未提供"
    elif product["price_basis"] == "item":
        quote = f"卖家报价S${price}/件"
        if quantity > 1:
            quote += f"，{quantity}件按单价估计合计S${Decimal(price) * quantity}（数量仍待核实）"
    elif product["price_basis"] == "bundle":
        quote = f"整组报价S${price}，不能当成单件价"
    else:
        quote = f"广告提到S${price}，计价范围待确认"
    conditions = {"new": "全新", "like_new": "近新", "good": "良好", "fair": "一般", "unknown": "未说明"}
    parts = [f"{product['title']}：{quote}；卖家描述成色{conditions[product['condition']]}。"]
    if product.get("over_accepted_budget"):
        parts.append("这条超出你当前保存的预算，只作备选比较；没有调整原预算。")
    if product["collection_area"]:
        parts.append("取货地点：" + product["collection_area"] + "（来源标注）")
    if include_details:
        parts.append("来源摘录：" + product["source_quote"][:350])
    if product["source_url"]:
        parts.append("来源：" + product["source_url"])
    return "\n".join(parts)

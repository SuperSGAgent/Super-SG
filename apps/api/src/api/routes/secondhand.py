"""Controlled private catalog import; never an AI-executable publication endpoint."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.domain.secondhand import ProductImport
from api.persistence.models import AdminGovernanceAudit, SecondhandProduct
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_admin_data
from api.services.secondhand import import_product, product_view

router = APIRouter(prefix="/api/v1/secondhand/catalog", tags=["secondhand-catalog"])
Admin = Annotated[AuthenticatedPrincipal, Depends(authorize_admin_data)]


class ProductStatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "withdrawn"]
    expected_version: int = Field(ge=1)


@router.post("/import", status_code=201)
def import_offer(request: ProductImport, principal: Admin):
    try:
        with SessionFactory.begin() as session:
            result = import_product(session, owner=principal.subject, request=request)
            session.add(AdminGovernanceAudit(action="secondhand.private_import", actor=principal.subject,
                reason="Manually imported source claim into private catalog, not public publication",
                target_type="secondhand_product", target_id=result["product_id"],
                details={"source_id": request.source_id}))
            return result
    except (ValueError, IntegrityError) as exc:
        raise HTTPException(status_code=409, detail={"code": "PRODUCT.SOURCE_CONFLICT"}) from exc


@router.get("")
def list_private_catalog(principal: Admin, offset: int = 0):
    if not 0 <= offset <= 10000:
        raise HTTPException(status_code=422, detail={"code": "PRODUCT.INVALID_OFFSET"})
    with SessionFactory() as session:
        rows = session.scalars(select(SecondhandProduct).where(SecondhandProduct.owner_user_id == principal.subject)
            .order_by(SecondhandProduct.created_at.desc(), SecondhandProduct.id).offset(offset).limit(50)).all()
        return {"items": [{**product_view(row), "status": row.status} for row in rows],
                "next_offset": offset + 50 if len(rows) == 50 else None}


@router.patch("/{product_id}")
def change_status(product_id: UUID, request: ProductStatusInput, principal: Admin):
    with SessionFactory.begin() as session:
        product = session.scalar(select(SecondhandProduct).where(SecondhandProduct.id == product_id,
            SecondhandProduct.owner_user_id == principal.subject).with_for_update())
        if product is None:
            raise HTTPException(status_code=404, detail={"code": "PRODUCT.NOT_FOUND"})
        if product.version != request.expected_version:
            raise HTTPException(status_code=409, detail={"code": "PRODUCT.VERSION_CONFLICT"})
        product.status = request.status
        product.version += 1
        session.add(AdminGovernanceAudit(action="secondhand.private_status", actor=principal.subject,
            reason="Private catalog visibility only; source quotation retained",
            target_type="secondhand_product", target_id=str(product_id), details={"status": request.status}))
        return {**product_view(product), "status": product.status}

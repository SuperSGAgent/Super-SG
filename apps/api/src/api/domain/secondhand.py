"""Buyer needs and source-reported product offers, independent of rental data."""

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)

Category = Literal["chair", "desk", "computer", "bicycle", "appliance", "other"]
Condition = Literal["new", "like_new", "good", "fair", "unknown"]


class MarketModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductImport(MarketModel):
    source_id: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=6000)
    category: Category = "other"
    asking_price_sgd: Decimal | None = Field(default=None, ge=0, le=10000000, decimal_places=2)
    price_basis: Literal["item", "bundle", "unknown"] = "unknown"
    offered_quantity: int | None = Field(default=None, ge=1, le=10000)
    condition: Condition = "unknown"
    collection_area: str | None = Field(default=None, max_length=240)
    source_url: HttpUrl | None = None
    source_quote: str = Field(min_length=1, max_length=6000)

    @field_validator("source_url")
    @classmethod
    def no_credentials_in_url(cls, value):
        if value and (value.username or value.password):
            raise ValueError("source URL must not contain credentials")
        return value


class ProductHandle(MarketModel):
    id: UUID
    version: int = Field(ge=1)
    title: str


class BuyerState(MarketModel):
    query: str = Field(default="", max_length=200)
    category: Category | None = None
    max_price_sgd: Decimal | None = Field(default=None, ge=0, le=10000000, decimal_places=2)
    quantity: int = Field(default=1, ge=1, le=100)
    preferred_condition: Condition | None = None
    observed_products: tuple[ProductHandle, ...] = Field(default=(), max_length=40)


class BuyerUpdateInput(MarketModel):
    query: str | None = Field(default=None, min_length=1, max_length=200)
    category: Category | None = None
    max_price_sgd: Decimal | None = Field(default=None, ge=0, le=10000000, decimal_places=2)
    clear_price_limit: bool = False
    quantity: int | None = Field(default=None, ge=1, le=100)
    preferred_condition: Condition | None = None
    clear_condition: bool = False
    evidence_quote: str = Field(min_length=1, max_length=1000,
        description="Exact current user quote authorizing buyer changes; hypothetical discussions do not change accepted budget.")


class BuyerUpdate(BuyerUpdateInput):
    tool: Literal["buyer.update"]


class ProductSearchInput(MarketModel):
    exploratory_max_price_sgd: Decimal | None = Field(default=None, ge=0, le=10000000, decimal_places=2,
        description="Read-only hypothetical price ceiling; NEVER changes accepted buyer budget.")
    exploration_quote: str | None = Field(default=None, min_length=1, max_length=1000)
    offset: int = Field(default=0, ge=0, le=10000)
    limit: int = Field(default=8, ge=1, le=12)


class ProductSearch(ProductSearchInput):
    tool: Literal["products.search"]


class ProductDetailInput(MarketModel):
    product_id: UUID


class ProductDetail(ProductDetailInput):
    tool: Literal["products.detail"]


class ProductCompareInput(MarketModel):
    product_ids: tuple[UUID, ...] = Field(min_length=2, max_length=4)

    @field_validator("product_ids")
    @classmethod
    def distinct(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("compare distinct products")
        return values


class ProductCompare(ProductCompareInput):
    tool: Literal["products.compare"]


ProductCall = Annotated[BuyerUpdate | ProductSearch | ProductDetail | ProductCompare, Field(discriminator="tool")]


class ProductSegment(MarketModel):
    kind: Literal["text", "budget", "products"]
    text: str = Field(default="", max_length=1500,
        description="Natural advice, not copied prices; actual offer prices are rendered by server from selected products.")
    source: str | None = None
    discussion_price_sgd: Decimal | None = Field(default=None, ge=0, le=10000000, decimal_places=2)
    evidence_quote: str | None = Field(default=None, max_length=1000)
    product_ids: tuple[UUID, ...] = Field(default=(), max_length=4)

    @model_validator(mode="after")
    def evidence_shape(self):
        if self.kind == "products" and (not self.source or not self.product_ids):
            raise ValueError("products segment needs current source and product IDs")
        if self.kind != "products" and (self.source or self.product_ids):
            raise ValueError("ordinary advice cannot carry product selection")
        if self.discussion_price_sgd is not None and (self.kind != "budget" or not self.evidence_quote):
            raise ValueError("price discussion needs budget segment and user quote")
        if self.kind == "text" and not self.text.strip():
            raise ValueError("text segment must have prose")
        return self


class ProductAnswer(MarketModel):
    intent: Literal["advice", "results", "no_results"] = "advice"
    segments: tuple[ProductSegment, ...] = Field(min_length=1, max_length=8)


class ProductStep(ProductAnswer):
    action: Literal["tools", "answer"]
    calls: tuple[ProductCall, ...] = Field(default=(), max_length=4)
    segments: tuple[ProductSegment, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def coherent(self):
        if self.action == "tools" and (not self.calls or self.segments):
            raise ValueError("tools contains calls only")
        if self.action == "answer" and (self.calls or not self.segments):
            raise ValueError("answer contains segments and no calls")
        return self

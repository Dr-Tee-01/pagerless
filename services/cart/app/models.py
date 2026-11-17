"""Request and response shapes for the cart API."""

from pydantic import BaseModel, Field


class AddItem(BaseModel):
    product_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(default=1, ge=1, le=99)


class SetQuantity(BaseModel):
    quantity: int = Field(ge=0, le=99)  # 0 removes the item


class CartItem(BaseModel):
    product_id: str
    name: str
    price_cents: int          # price when it was added (a snapshot from catalog)
    quantity: int
    line_total_cents: int


class Cart(BaseModel):
    cart_id: str
    items: list[CartItem]
    item_count: int
    total_cents: int
    expires_in_seconds: int | None  # None = empty cart (nothing stored in Redis)

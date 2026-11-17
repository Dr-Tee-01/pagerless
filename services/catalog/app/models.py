"""The shape of a product: what the API accepts and returns.

Pydantic checks every incoming request against these classes. A request with a
negative price or a missing name is rejected with HTTP 422 before our code runs.
"""

from pydantic import BaseModel, Field


class ProductIn(BaseModel):
    """What a client sends to create a product."""

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    category: str = Field(min_length=1, max_length=50)
    # Money is stored as a whole number of the smallest unit (paise/cents), never a
    # float: 0.1 + 0.2 == 0.30000000000000004 in floating point, which is unacceptable for prices.
    price_cents: int = Field(ge=0)
    stock: int = Field(default=0, ge=0)
    tags: list[str] = Field(default_factory=list)


class ProductUpdate(BaseModel):
    """What a client sends to change a product. Every field is optional."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, min_length=1, max_length=50)
    price_cents: int | None = Field(default=None, ge=0)
    stock: int | None = Field(default=None, ge=0)
    tags: list[str] | None = None


class Product(ProductIn):
    """What the API returns: the product plus its id."""

    id: str

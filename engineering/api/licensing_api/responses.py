"""The success shapes every route returns, and the paging and sorting query parameters."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Query
from pydantic import BaseModel, ConfigDict

from licensing_api.errors import AppError, ErrorCode

MAX_PAGE_SIZE = 100


def example(**fields: Any) -> Callable[[dict[str, Any], type[BaseModel]], None]:
    """Build a value for a model's ``json_schema_extra`` that adds one example to the model's OpenAPI schema.

    The example is the model built from ``fields``, so an example that no longer fits the model
    raises an error when the schema is generated.
    """

    def add_example_to_schema(schema: dict[str, Any], model: type[BaseModel]) -> None:
        schema['examples'] = [model(**fields).model_dump(mode='json')]

    return add_example_to_schema


class Data[T](BaseModel):
    """``{"data": ...}``: one resource. Errors use ``ErrorResponse``, never this."""

    data: T


class Page(BaseModel):
    """Where a page sits in a list: its 1-based ``number``, its ``size``, and the ``total`` count across all pages."""

    model_config = ConfigDict(json_schema_extra=example(number=1, size=25, total=1))

    number: int
    size: int
    total: int


class Paged[T](BaseModel):
    """``{"data": [...], "page": {...}}``: one page of a list."""

    data: list[T]
    page: Page


@dataclass(frozen=True)
class SortKey:
    """One field in a ``sort`` parameter, and whether it sorts descending."""

    field: str
    descending: bool


@dataclass(frozen=True)
class PageQuery:
    """A validated ``?page=&page_size=&sort=`` request."""

    page: int
    page_size: int
    sort: tuple[SortKey, ...]

    @property
    def offset(self) -> int:
        """The number of rows to skip to reach this page."""
        return (self.page - 1) * self.page_size

    def build_page(self, total: int) -> Page:
        """Build the ``Page`` a response returns for this request, given the ``total`` number of rows across all pages."""
        return Page(number=self.page, size=self.page_size, total=total)


def page_query(*sortable: str, default_sort: str) -> Any:
    """Build the FastAPI dependency that reads ``?page=1&page_size=25&sort=field,-field`` into a ``PageQuery``.

    A ``-`` before a field sorts it descending. Only the fields named in ``sortable`` may be
    sorted on; any other field is a 422. ``default_sort`` is the ``sort`` value used when the
    request gives none.
    """
    defaults = _parse_sort(default_sort)
    if unknown := [key.field for key in defaults if key.field not in sortable]:
        raise ValueError(f'default_sort names fields that are not sortable: {unknown}')

    async def read_page_query(
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 25,
        sort: Annotated[str | None, Query()] = None,
    ) -> PageQuery:
        keys = _parse_sort(sort) if sort else defaults
        if unknown := [key.field for key in keys if key.field not in sortable]:
            raise AppError(
                422,
                ErrorCode.ValidationError,
                [f'query.sort: cannot sort by {field}' for field in unknown],
            )
        return PageQuery(page=page, page_size=page_size, sort=keys)

    return Depends(read_page_query)


def _parse_sort(value: str) -> tuple[SortKey, ...]:
    return tuple(
        SortKey(field=part.removeprefix('-'), descending=part.startswith('-'))
        for part in (piece.strip() for piece in value.split(','))
        if part
    )

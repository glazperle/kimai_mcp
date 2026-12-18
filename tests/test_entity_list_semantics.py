"""Entity list filters mean what their names say."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from kimai_mcp.client import KimaiClient
from kimai_mcp.models import Invoice, Project
from kimai_mcp.tools.errors import ToolError
from kimai_mcp.tools.registry import dispatch_tool

_TZ = timezone.utc


def _project(id: int, start: tuple | None, end: tuple | None) -> Project:
    return Project(
        id=id, name=f"P{id}",
        start=datetime(*start, tzinfo=_TZ) if start else None,
        end=datetime(*end, tzinfo=_TZ) if end else None,
    )


@pytest.mark.asyncio
async def test_project_period_returns_every_project_running_in_it():
    """Kimai ANDs start/end as "running on the first day AND on the last day",
    which dropped every project that started or ended inside the period."""
    client = AsyncMock(spec=KimaiClient)
    client.get_projects.return_value = [
        _project(1, (2026, 3, 1), (2026, 6, 30)),   # inside
        _project(2, (2025, 1, 1), None),             # open-ended, spans it
        _project(3, (2025, 1, 1), (2025, 12, 31)),   # ended before
        _project(4, (2027, 1, 1), None),             # starts after
        _project(5, None, None),                     # no dates
    ]

    text = (await dispatch_tool(client, "entity", {
        "type": "project", "action": "list",
        "filters": {"begin": "2026-01-01T00:00:00", "end": "2026-12-31T00:00:00"},
    }))[0].text

    sent = client.get_projects.await_args.args[0]
    assert (sent.ignore_dates, sent.start, sent.end) == ("1", None, None)
    assert "Found 3 projects" in text
    for shown in ("(ID: 1)", "(ID: 2)", "(ID: 5)"):
        assert shown in text
    for hidden in ("(ID: 3)", "(ID: 4)"):
        assert hidden not in text


@pytest.mark.asyncio
async def test_tag_list_refuses_two_different_names():
    client = AsyncMock(spec=KimaiClient)
    with pytest.raises(ToolError, match="either 'name' or 'term'"):
        await dispatch_tool(client, "entity", {
            "type": "tag", "action": "list", "filters": {"name": "a", "term": "b"},
        })


@pytest.mark.asyncio
async def test_empty_meta_values_are_not_printed_as_none():
    client = AsyncMock(spec=KimaiClient)
    client.get_invoice.return_value = Invoice(
        id=1, invoiceNumber="R-1", customer={"id": 1, "name": "Acme"}, user={"id": 1, "username": "u"},
        createdAt="2026-10-01T10:00:00+0200", currency="EUR", metaFields=[{"name": "po", "value": None}],
    )

    text = (await dispatch_tool(client, "entity", {"type": "invoice", "action": "get", "id": 1}))[0].text

    assert "- po: (empty)" in text
    assert "None" not in text


@pytest.mark.asyncio
async def test_set_preferences_prints_empty_values_as_empty():
    from kimai_mcp.models import UserEntity

    client = AsyncMock(spec=KimaiClient)
    client.update_user_preferences.return_value = UserEntity(
        id=5, username="john", enabled=True,
        preferences=[{"name": "work_start_day", "value": None}, {"name": "holidays", "value": ""}],
    )

    text = (await dispatch_tool(client, "entity", {
        "type": "user", "action": "set_preferences", "id": 5, "preferences": [{"name": "holidays", "value": ""}],
    }))[0].text

    assert "None" not in text
    assert "- work_start_day: (empty)" in text
    # once in "Updated preferences" (the input), once in "All current preferences"
    assert text.count("- holidays: (empty)") == 2


# Listings leave out meta fields without a value; a single record shows them all.
_META = [
    {"name": "billing_note", "value": None},
    {"name": "retainer_start", "value": ""},
    {"name": "cost_center", "value": "CC-4711"},
    {"name": "contact_line", "value": "first\nsecond"},
    {"name": "literal", "value": "(empty)"},
]


def _record(kind: str, meta: list[dict]):
    from kimai_mcp.models import Activity, Customer

    common = {"id": 7, "name": "Example", "metaFields": meta}
    if kind == "customer":
        return Customer(**common)
    if kind == "project":
        return Project(**common, customer=1)
    if kind == "activity":
        return Activity(**common)
    return Invoice(
        id=7, invoiceNumber="R-7", customer={"id": 1, "name": "Example"}, user={"id": 1, "username": "u"},
        createdAt="2026-10-01T10:00:00+0200", currency="EUR", metaFields=meta,
    )


_CALLS = {
    "customer": ("get_customers", "get_customer"),
    "project": ("get_projects", "get_project"),
    "activity": ("get_activities", "get_activity"),
    "invoice": ("get_invoices", "get_invoice"),
}


async def _text(kind: str, action: str, meta: list[dict]) -> str:
    client = AsyncMock(spec=KimaiClient)
    list_method, get_method = _CALLS[kind]
    getattr(client, list_method).return_value = [_record(kind, meta)]
    getattr(client, get_method).return_value = _record(kind, meta)
    arguments = {"type": kind, "action": action}
    if action == "get":
        arguments["id"] = 7
    return (await dispatch_tool(client, "entity", arguments))[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", list(_CALLS))
async def test_list_leaves_out_empty_meta_fields(kind):
    text = await _text(kind, "list", _META)

    assert "billing_note" not in text
    assert "retainer_start" not in text
    assert "(empty)\n" not in text
    assert "Meta Fields:\n" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", list(_CALLS))
async def test_list_shows_meta_fields_with_a_value_quoted_as_in_get(kind):
    text = await _text(kind, "list", _META)

    assert "  - cost_center: CC-4711\n" in text
    # No value starts a line of its own, and the text '(empty)' is not taken for an empty field.
    assert '  - contact_line: "first\\nsecond"\n' in text
    assert '  - literal: "(empty)"\n' in text


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", list(_CALLS))
async def test_list_prints_no_meta_header_when_every_field_is_empty(kind):
    text = await _text(kind, "list", _META[:2])

    assert "Meta Fields" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", list(_CALLS))
async def test_get_shows_every_meta_field_including_empty_ones(kind):
    text = await _text(kind, "get", _META)

    assert "  - billing_note: (empty)\n" in text
    assert "  - retainer_start: (empty)\n" in text
    assert "  - cost_center: CC-4711\n" in text
    assert '  - literal: "(empty)"\n' in text

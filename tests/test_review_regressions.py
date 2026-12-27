"""Regressions for defects found reviewing the v2.16.0 diff.

Each test states the observable failure it prevents, because most of these are
silent: the tool reported success while the API never received the field, or a
guard logged that it was doing its job while the next line undid it.
"""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp.client import Client
from mcp.types import CallToolRequestParams

from kimai_mcp.client import KimaiAPIError, KimaiClient
from kimai_mcp.models import (
    AbsenceForm,
    ActivityFilter,
    CustomerFilter,
    ProjectFilter,
    RateForm,
    TimesheetEditForm,
    TimesheetEntity,
)
from kimai_mcp.oauth import KimaiOAuthProvider
from kimai_mcp.server import KimaiMCPServer
from kimai_mcp.tools.errors import ToolError
from kimai_mcp.tools.registry import dispatch_tool
from kimai_mcp.user_config import UserConfig, UsersConfig

# ---------------------------------------------------------------------------
# Aliased fields must survive being passed by their Python name
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "kwargs", "expected_key", "expected_value"),
    [
        (AbsenceForm, {"comment": "c", "date": "2026-09-01", "type": "other", "half_day": True}, "halfDay", True),
        (RateForm, {"rate": 50.0, "is_fixed": True}, "isFixed", True),
        (RateForm, {"rate": 50.0, "internal_rate": 20.0}, "internalRate", 20.0),
        (TimesheetEditForm, {"project": 1, "break_duration": 1800}, "break", "0:30:00"),
        (CustomerFilter, {"order_by": "name"}, "orderBy", "name"),
        (ProjectFilter, {"order_by": "name"}, "orderBy", "name"),
        (ActivityFilter, {"order_by": "name"}, "orderBy", "name"),
    ],
    ids=lambda v: v if isinstance(v, str) else "",
)
def test_field_name_reaches_the_wire(model, kwargs, expected_key, expected_value):
    """Passing the Python name must not silently drop the field.

    Without populate_by_name pydantic ignored the field name, so e.g.
    AbsenceForm(half_day=True) serialized without halfDay: Kimai booked a full
    day off the user's quota and the tool still answered "Created absence".
    """
    payload = model(**kwargs).model_dump(exclude_none=True, by_alias=True)
    assert payload.get(expected_key) == expected_value


def test_alias_spelling_still_accepted():
    """API responses use the aliases; both spellings have to keep working."""
    form = AbsenceForm(comment="c", date="2026-09-01", type="other", halfDay=True)
    assert form.half_day is True


# ---------------------------------------------------------------------------
# Tool arguments are validated against the schema (SDK 2.x dropped this)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"type": "customer", "action": "update", "id": 1, "data": {"langauge": "de"}},
         "Additional properties are not allowed"),
        ({"type": "customer", "action": "frobnicate"}, "is not one of"),
    ],
    ids=["typo_in_nested_data", "invalid_enum"],
)
async def test_invalid_arguments_are_rejected(arguments, expected):
    """A typo must not turn into an empty PATCH reported as success.

    The entity data schemas are additionalProperties:false while the pydantic
    forms ignore extras, so an unvalidated {"langauge": "de"} produced an empty
    request body and the answer "Updated Customer: ...".
    """
    client = AsyncMock(spec=KimaiClient)
    with pytest.raises(ToolError, match=f"Input validation error.*{expected}"):
        await dispatch_tool(client, "entity", arguments)
    client.update_customer.assert_not_called()


@pytest.mark.asyncio
async def test_valid_arguments_pass_validation():
    client = AsyncMock(spec=KimaiClient)
    client.get_customers.return_value = []
    result = await dispatch_tool(client, "entity", {"type": "customer", "action": "list"})
    assert result


def test_schema_validator_is_built_once_per_schema():
    """jsonschema.validate() re-checks the schema on every call (~70 ms for entity)."""
    from kimai_mcp.tools import registry, validation

    tool = registry.entity_tool()
    registry.validate_arguments(tool, {"type": "customer", "action": "list"})
    before = validation._validator.cache_info()
    registry.validate_arguments(registry.entity_tool(), {"type": "project", "action": "list"})
    after = validation._validator.cache_info()
    assert (after.hits, after.misses) == (before.hits + 1, before.misses)


# ---------------------------------------------------------------------------
# Nothing may escape _call_tool as a protocol error
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_client_construction_failure_is_an_is_error_result():
    """A broken CA path must not leave the handler as a JSON-RPC error.

    SDK 1.x wrapped the whole handler; SDK 2.x does not, so _ensure_client()
    running outside the try turned a FileNotFoundError into a protocol error
    that clients cannot attribute to the tool call.
    """
    server = KimaiMCPServer(
        base_url="http://example.invalid", api_token="t", ssl_verify="/nonexistent/ca.pem"
    )
    result = await server._call_tool(
        None, CallToolRequestParams(name="entity", arguments={"type": "project", "action": "list"})
    )
    assert result.is_error is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"project_name": "X", "end": "2026-01-01T00:00:00"}, "begin"),
        ({"project_name": "X", "begin": "01/2026", "end": "2026-01-01T00:00:00"}, "Invalid date time"),
    ],
    ids=["missing_begin", "malformed_begin"],
)
async def test_analyze_project_team_reports_bad_input_readably(arguments, expected):
    """No bare KeyError repr ("Error: 'begin'") or raw fromisoformat message.

    Required arguments were subscripted above the try block, so with the SDK's
    own validation gone the client saw the interpreter's error text.
    """
    async with Client(_server_with_stub_client()) as mcp:
        result = await mcp.call_tool("analyze_project_team", arguments)

    assert result.is_error is True
    text = "\n".join(c.text for c in result.content)
    assert expected in text
    assert text != "Error: 'begin'"


def _server_with_stub_client():
    server = KimaiMCPServer(base_url="http://example.invalid", api_token="t")
    server.client = AsyncMock(spec=KimaiClient)
    return server.server


# ---------------------------------------------------------------------------
# Statistics must not fail the whole listing on mixed naive/aware bounds
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_offset_date_filters_are_rejected_with_a_clear_error():
    r"""Kimai's listing only takes local ``Y-m-d\TH:i:s`` and answers an offset
    with a bare 400, so the tool rejects it up front and says what to send.

    This replaces a test that pinned "an offset on one bound does not fail the
    listing": it only passed because the client was a mock.
    """
    from kimai_mcp.tools import timesheet_consolidated as ts

    client = AsyncMock(spec=KimaiClient)
    client.get_timesheets.return_value = ([], True)
    client.get_projects.return_value = []
    for end in ("2026-06-01T00:00:00+00:00", "2026-06-01T00:00:00Z"):
        with pytest.raises(ToolError, match="without an offset"):
            await ts.handle_timesheet(
                client,
                action="list",
                filters={"user_scope": "self", "begin": "2025-01-01", "end": end, "calculate_stats": True},
            )
    client.get_timesheets.assert_not_awaited()


# ---------------------------------------------------------------------------
# Refresh rotation must not orphan the old access token
# ---------------------------------------------------------------------------


def _provider() -> KimaiOAuthProvider:
    cfg = UsersConfig(users={"alice-abcdefghijkl": UserConfig(
        kimai_url="http://x", kimai_token="t", auth_secret="s")})
    return KimaiOAuthProvider(users_config=cfg, public_url="https://mcp.example.com")


def test_rotated_access_token_is_revoked_with_its_refresh_token():
    """A rotated-away access token must not outlive revocation.

    It used to stay in _access_tokens while both mappings dropped it, so
    revoke_token could no longer reach it and it kept authenticating for the
    rest of its TTL - one unrevocable token per refresh.
    """
    provider = _provider()
    first = provider._issue_token_pair(
        client_id="c1", scopes=["mcp"], subject="alice-abcdefghijkl", resource=None
    )
    provider._remove_refresh_token(first.refresh_token)

    assert asyncio.run(provider.load_access_token(first.access_token)) is None


# ---------------------------------------------------------------------------
# Conditional Kimai fields need an actionable error, not a bare 400
# ---------------------------------------------------------------------------


def test_extra_field_rejection_explains_itself():
    """Kimai builds its API forms from the enabled features.

    `break` exists on the timesheet form only when 'Break time' is enabled, so
    the same request succeeds on one instance and fails on another with a
    message that names no field. Verified against a real instance that has the
    setting off.
    """
    from kimai_mcp.server import format_api_error

    text = format_api_error(KimaiAPIError(
        "Validation Failed", status_code=400,
        details={"errors": ["This form should not contain extra fields."]},
    ))
    assert "Break time" in text
    assert "Settings > Timesheet" in text
    assert "edit_billable_own_timesheet" in text
    assert "'email' is absent on the token's own account since Kimai 2.78" in text
    assert "should not contain extra fields" in text  # raw details still shown


def test_ordinary_validation_error_gets_no_break_hint():
    from kimai_mcp.server import format_api_error

    text = format_api_error(KimaiAPIError(
        "Validation Failed", status_code=400,
        details={"errors": {"begin": ["This value is not valid."]}},
    ))
    assert "Break time" not in text


# ---------------------------------------------------------------------------
# Omitted optional timesheet fields must stay omitted on the wire
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_timesheet_create_does_not_invent_billable_or_tags():
    """A plain create must work for a token that cannot edit billable state.

    Kimai removes the ``billable`` field from the API form unless the token has
    ``edit_billable_own_timesheet``. The old handler defaulted it to True and
    also always added an empty ``tags`` field, so omitting both fields still
    submitted them. The resulting request was rejected as extra fields.
    """
    from kimai_mcp.tools.timesheet_consolidated import _handle_timesheet_create

    client = AsyncMock(spec=KimaiClient)
    client.create_timesheet.return_value = TimesheetEntity(
        id=1,
        project=1,
        activity=1,
        begin="2026-09-08T09:00:00+00:00",
        end="2026-09-08T10:00:00+00:00",
    )

    await _handle_timesheet_create(
        client,
        {
            "project": 1,
            "activity": 1,
            "begin": "2026-09-08T09:00:00+00:00",
            "end": "2026-09-08T10:00:00+00:00",
        },
    )

    form = client.create_timesheet.await_args.args[0]
    payload = form.model_dump(exclude_none=True, by_alias=True)
    assert "billable" not in payload
    assert "tags" not in payload
    assert "break" not in payload
# ---------------------------------------------------------------------------
# A 2xx that carries a form-error envelope is still a failure
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_http_200_carrying_a_validation_envelope_raises(httpx_mock):
    """Kimai answers an INVALID timesheet, user or team PATCH with HTTP 200 and
    the serialized form (``new View($form, Response::HTTP_OK)``), not a 4xx.
    That body used to be fed to the response model, so the user saw a raw
    pydantic error ("3 validation errors for TimesheetEntity") and none of the
    hints in format_api_error() ever ran on an update.
    """
    httpx_mock.add_response(
        url="https://kimai.example.com/api/timesheets/1",
        method="PATCH",
        status_code=200,
        json={
            "code": 400,
            "message": "Validation Failed",
            "errors": {
                "children": {"project": {}, "activity": {}},
                "errors": ["This form should not contain extra fields."],
            },
        },
    )

    async with KimaiClient("https://kimai.example.com", "t") as client:
        with pytest.raises(KimaiAPIError) as excinfo:
            await client.update_timesheet(1, TimesheetEditForm(description="x"))

    from kimai_mcp.server import format_api_error

    assert excinfo.value.status_code == 400
    assert "extra fields" in str(excinfo.value.details)
    # and the hint the envelope was hiding is reachable again
    assert "billable" in format_api_error(excinfo.value)


@pytest.mark.asyncio
async def test_an_ordinary_entity_response_is_not_mistaken_for_an_error(httpx_mock):
    """The envelope check keys on an integer ``code`` >= 400 next to a string
    ``message``; a normal entity body must pass through untouched."""
    httpx_mock.add_response(
        url="https://kimai.example.com/api/timesheets/1",
        method="PATCH",
        status_code=200,
        json={
            "id": 1,
            "project": 2,
            "activity": 3,
            "begin": "2026-09-08T09:00:00+00:00",
            "description": "x",
        },
    )

    async with KimaiClient("https://kimai.example.com", "t") as client:
        ts = await client.update_timesheet(1, TimesheetEditForm(description="x"))

    assert ts.id == 1


@pytest.mark.asyncio
async def test_invalid_input_value_is_a_readable_tool_error():
    """A value the schema allows but a request model rejects (here a sort field
    Kimai's API does not accept) must say which field and why, not dump
    pydantic's report with type codes and documentation links."""
    client = AsyncMock(spec=KimaiClient)
    with pytest.raises(ToolError) as excinfo:
        await dispatch_tool(client, "entity", {
            "type": "project", "action": "list", "filters": {"order_by": "orderNumber"},
        })
    message = str(excinfo.value)
    assert "'order_by'" in message
    assert "'id', 'name' or 'customer'" in message
    assert "errors.pydantic.dev" not in message
    client.get_projects.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_form_value_names_the_field_as_the_caller_sends_it():
    """timesheet create builds its form with break_duration=...; the caller and
    the schema call the field `break`."""
    client = AsyncMock(spec=KimaiClient)
    with pytest.raises(ToolError) as excinfo:
        await dispatch_tool(client, "timesheet", {
            "action": "create", "data": {"project": 1, "activity": 1, "break": "90"},
        })
    assert "invalid value for 'break':" in str(excinfo.value)



@pytest.mark.asyncio
async def test_dispatch_builds_each_tool_validator_once():
    from kimai_mcp.tools import registry

    client = AsyncMock(spec=KimaiClient)
    client.get_customers.return_value = []
    await dispatch_tool(client, "entity", {"type": "customer", "action": "list"})
    before = registry._tool_validator.cache_info()
    await dispatch_tool(client, "entity", {"type": "customer", "action": "list"})
    after = registry._tool_validator.cache_info()
    assert (after.hits, after.misses) == (before.hits + 1, before.misses)


@pytest.mark.asyncio
async def test_rate_errors_name_the_key_the_rate_schema_declares():
    """The rate data schema declares internal_rate (Python name), unlike most
    forms; naming the alias would point at a key the schema rejects."""
    client = AsyncMock(spec=KimaiClient)
    with pytest.raises(ToolError, match="'internal_rate'"):
        await dispatch_tool(client, "rate", {
            "entity": "project", "entity_id": 1, "action": "add",
            "data": {"rate": 1, "internal_rate": 10 ** 400},
        })



@pytest.mark.asyncio
async def test_integral_floats_reach_handlers_as_ints():
    """JSON Schema's "integer" accepts 1.0, which Kimai answers with 404 (/timesheets/1.0)."""
    from datetime import datetime, timezone

    from kimai_mcp.models import TimesheetEntity

    client = AsyncMock(spec=KimaiClient)
    client.get_timesheet.return_value = TimesheetEntity(
        id=1, project=1, activity=1, begin=datetime(2026, 1, 1, 9, tzinfo=timezone.utc),
    )
    await dispatch_tool(client, "timesheet", {"action": "get", "id": 1.0})
    sent = client.get_timesheet.await_args.args[0]
    assert type(sent) is int


def test_entity_page_and_size_have_a_minimum():
    from kimai_mcp.tools.registry import all_tools, validate_arguments

    tool = next(t for t in all_tools() if t.name == "entity")
    with pytest.raises(ToolError, match="minimum"):
        validate_arguments(tool, {"type": "invoice", "action": "list", "filters": {"size": 0}})

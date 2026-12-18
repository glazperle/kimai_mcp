"""``entity`` create/update with ``data.metaFields`` on customers, projects, activities.

Kimai binds ``metaFields`` on these forms as a ``MetaFieldsCollectionType``
(``src/Form/Type/MetaFieldsCollectionType.php``, read at 2.75.0): a collection
keyed by the field's name with ``allow_add: false``. The ``[{"name", "value"}]``
list the tool accepts is indexed 0, 1, ... and Kimai refused every such request
with ``This form should not contain extra fields.`` (seen in production on both
``POST /api/projects`` and ``PATCH /api/projects/{id}``).

The fix keeps the list shape for callers, leaves it off the form and writes each
field through ``PATCH /{entity}/{id}/meta``, the endpoint the ``meta`` tool uses.
These tests drive the real ``KimaiClient`` down to ``_request``, so they see the
bodies that would go on the wire.
"""

import pytest

from kimai_mcp.client import KimaiAPIError, KimaiClient
from kimai_mcp.tools.errors import ToolError
from kimai_mcp.tools.registry import dispatch_tool

PLURAL = {"customer": "customers", "project": "projects", "activity": "activities"}

CREATE_DATA = {
    "customer": {
        "name": "ACME",
        "country": "DE",
        "currency": "EUR",
        "timezone": "Europe/Berlin",
    },
    "project": {"name": "Relaunch", "customer": 1},
    "activity": {"name": "Development"},
}

META = [
    {"name": "abrechnungsmodell", "value": "aufwand"},
    {"name": "kostenstelle", "value": "K-42"},
]


class Recorder:
    """Stands in for ``KimaiClient._request``: records each call, answers like Kimai."""

    def __init__(self, entity_type: str, new_id: int = 125, fail: dict | None = None):
        self.entity_type = entity_type
        self.new_id = new_id
        self.fail = fail or {}  # meta field name -> exception
        self.calls: list[tuple[str, str, dict | None]] = []
        self.meta: list[dict] = []

    def _entity(self, entity_id: int) -> dict:
        body = {"id": entity_id, "name": "X", "metaFields": list(self.meta)}
        if self.entity_type == "project":
            body["customer"] = 1
        return body

    async def __call__(self, method: str, endpoint: str, **kwargs):
        body = kwargs.get("json")
        self.calls.append((method, endpoint, body))
        if endpoint.endswith("/meta"):
            if body["name"] in self.fail:
                raise self.fail[body["name"]]
            self.meta = [m for m in self.meta if m["name"] != body["name"]] + [body]
            return self._entity(int(endpoint.split("/")[2]))
        if method == "POST":
            return self._entity(self.new_id)
        return self._entity(int(endpoint.split("/")[2]))

    def form_bodies(self) -> list[dict]:
        return [
            body
            for method, endpoint, body in self.calls
            if not endpoint.endswith("/meta")
        ]

    def meta_calls(self) -> list[tuple[str, str, dict]]:
        return [call for call in self.calls if call[1].endswith("/meta")]


def make_client(recorder: Recorder) -> KimaiClient:
    client = KimaiClient("https://kimai.example.com", "token")
    client._request = recorder
    return client


def _arguments(entity_type: str, action: str, meta=META) -> dict:
    if action == "create":
        return {
            "type": entity_type,
            "action": "create",
            "data": {**CREATE_DATA[entity_type], "metaFields": meta},
        }
    return {
        "type": entity_type,
        "action": "update",
        "id": 125,
        "data": {"name": "Renamed", "metaFields": meta},
    }


CASES = [(entity, action) for entity in PLURAL for action in ("create", "update")]


@pytest.mark.asyncio
@pytest.mark.parametrize(("entity_type", "action"), CASES)
async def test_form_body_never_carries_meta_fields(entity_type, action):
    recorder = Recorder(entity_type)

    await dispatch_tool(
        make_client(recorder), "entity", _arguments(entity_type, action)
    )

    bodies = recorder.form_bodies()
    assert len(bodies) == 1
    assert "metaFields" not in bodies[0]
    assert "meta_fields" not in bodies[0]
    # The rest of the data still goes on the form.
    expected = {k for k in _arguments(entity_type, action)["data"] if k != "metaFields"}
    assert set(bodies[0]) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(("entity_type", "action"), CASES)
async def test_each_meta_field_goes_to_the_meta_endpoint(entity_type, action):
    recorder = Recorder(entity_type)

    result = await dispatch_tool(
        make_client(recorder), "entity", _arguments(entity_type, action)
    )

    method = "POST" if action == "create" else "PATCH"
    form_endpoint = f"/{PLURAL[entity_type]}" + ("" if action == "create" else "/125")
    # The form first, then one PATCH per field, in the caller's order, on the
    # ID Kimai answered with (on create, the new record).
    assert recorder.calls == [
        (method, form_endpoint, recorder.calls[0][2]),
        ("PATCH", f"/{PLURAL[entity_type]}/125/meta", META[0]),
        ("PATCH", f"/{PLURAL[entity_type]}/125/meta", META[1]),
    ]
    text = result[0].text
    assert text.startswith("Created " if action == "create" else "Updated ")
    # The answer of the last meta request is the one shown: it has every field.
    assert "abrechnungsmodell" in text
    assert "K-42" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_type", list(PLURAL))
async def test_without_meta_fields_no_meta_request(entity_type):
    recorder = Recorder(entity_type)
    arguments = _arguments(entity_type, "update")
    del arguments["data"]["metaFields"]

    await dispatch_tool(make_client(recorder), "entity", arguments)

    assert recorder.meta_calls() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_type", list(PLURAL))
async def test_partial_failure_on_create_names_the_new_id_and_the_field(entity_type):
    recorder = Recorder(
        entity_type,
        fail={
            "kostenstelle": KimaiAPIError(
                "Unknown meta-field requested",
                404,
                method="PATCH",
                endpoint=f"/{PLURAL[entity_type]}/125/meta",
            ),
        },
    )

    with pytest.raises(ToolError) as excinfo:
        await dispatch_tool(
            make_client(recorder), "entity", _arguments(entity_type, "create")
        )

    message = str(excinfo.value)
    # Not a plain success, and not a plain failure either: the record exists.
    assert message.startswith(
        f"Created {entity_type} ID 125, but 1 of 2 meta field(s) could not be written"
    )
    assert "kostenstelle" in message
    assert "Unknown meta-field requested (HTTP 404)" in message
    assert "do not create it again" in message
    assert f"entity={entity_type}, entity_id=125" in message
    # The field that worked was written, and the other one was still tried.
    assert [body["name"] for _, _, body in recorder.meta_calls()] == [
        "abrechnungsmodell",
        "kostenstelle",
    ]
    assert "aufwand" in message


@pytest.mark.asyncio
async def test_partial_failure_on_update_is_an_error_too():
    recorder = Recorder(
        "project",
        fail={
            "abrechnungsmodell": KimaiAPIError("Access denied.", 403),
            "kostenstelle": KimaiAPIError("Access denied.", 403),
        },
    )

    with pytest.raises(ToolError) as excinfo:
        await dispatch_tool(
            make_client(recorder), "entity", _arguments("project", "update")
        )

    message = str(excinfo.value)
    assert message.startswith(
        "Updated project ID 125, but 2 of 2 meta field(s) could not be written:"
    )
    assert "do not create it again" not in message
    assert message.count("(HTTP 403)") == 2


@pytest.mark.asyncio
async def test_a_failing_form_writes_no_meta_field():
    """The meta fields are written only after Kimai saved the entity."""
    recorder = Recorder("project")

    async def refuse(method, endpoint, **kwargs):
        recorder.calls.append((method, endpoint, kwargs.get("json")))
        raise KimaiAPIError("Validation Failed", 400)

    client = make_client(recorder)
    client._request = refuse

    with pytest.raises(KimaiAPIError):
        await dispatch_tool(client, "entity", _arguments("project", "create"))

    assert recorder.meta_calls() == []


@pytest.mark.asyncio
async def test_meta_field_value_must_be_a_string():
    """The schema keeps the list shape and its types for callers."""
    recorder = Recorder("project")

    with pytest.raises(ToolError):
        await dispatch_tool(
            make_client(recorder),
            "entity",
            _arguments("project", "update", meta=[{"name": "x", "value": 1}]),
        )

    assert recorder.calls == []


def _meta_only(entity_type: str, meta=META) -> dict:
    return {"type": entity_type, "action": "update", "id": 125, "data": {"metaFields": meta}}


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_type", list(PLURAL))
async def test_meta_only_update_sends_no_entity_patch(entity_type):
    """Its body would be empty: a request that changes nothing."""
    recorder = Recorder(entity_type)

    result = await dispatch_tool(make_client(recorder), "entity", _meta_only(entity_type))

    assert recorder.form_bodies() == []
    assert [endpoint for _, endpoint, _ in recorder.calls] == [f"/{PLURAL[entity_type]}/125/meta"] * 2
    text = result[0].text
    assert text.startswith("Updated ")
    assert "abrechnungsmodell" in text
    assert "K-42" in text


@pytest.mark.asyncio
async def test_meta_only_update_that_fails_does_not_claim_an_update():
    recorder = Recorder(
        "project",
        fail={
            "abrechnungsmodell": KimaiAPIError("Access denied.", 403),
            "kostenstelle": KimaiAPIError("Access denied.", 403),
        },
    )

    with pytest.raises(ToolError) as excinfo:
        await dispatch_tool(make_client(recorder), "entity", _meta_only("project"))

    message = str(excinfo.value)
    assert message.startswith("2 of 2 meta field(s) of project ID 125 could not be written:")
    assert "Updated" not in message
    assert "itself is saved" not in message
    assert "entity=project, entity_id=125" in message
    assert recorder.form_bodies() == []


@pytest.mark.asyncio
async def test_meta_only_update_with_one_failure_shows_the_written_record():
    recorder = Recorder(
        "project",
        fail={"kostenstelle": KimaiAPIError("Unknown meta-field requested", 404)},
    )

    with pytest.raises(ToolError) as excinfo:
        await dispatch_tool(make_client(recorder), "entity", _meta_only("project"))

    message = str(excinfo.value)
    assert message.startswith("1 of 2 meta field(s) of project ID 125 could not be written (1 were):")
    assert "\nUpdated Project: X (ID: 125)" in message
    assert "aufwand" in message


@pytest.mark.asyncio
async def test_update_with_an_empty_meta_list_still_patches_the_entity():
    """Nothing to write through /meta, so the update keeps its old shape."""
    recorder = Recorder("project")

    await dispatch_tool(make_client(recorder), "entity", _meta_only("project", meta=[]))

    assert recorder.form_bodies() == [{}]
    assert recorder.meta_calls() == []


@pytest.mark.asyncio
async def test_meta_only_update_of_a_missing_entity_blames_the_id_not_the_name():
    """Without the entity PATCH, an unknown ID shows up as a 404 from /meta."""
    missing = KimaiAPIError('App\\Entity\\Project object not found by "EntityValueResolver".', 404)
    recorder = Recorder("project", fail={"abrechnungsmodell": missing, "kostenstelle": missing})

    with pytest.raises(ToolError) as excinfo:
        await dispatch_tool(make_client(recorder), "entity", _meta_only("project"))

    message = str(excinfo.value)
    assert message.count("no project with this ID, or the token may not open it") == 2
    assert "internal name" not in message

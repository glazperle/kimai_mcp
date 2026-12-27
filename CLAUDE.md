# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Development Commands

### Install Dependencies
```bash
# Install package in development mode
pip install -e .

# Install with dev dependencies for testing and linting
pip install -e ".[dev]"
```

### Testing
```bash
# Run all tests
pytest tests/ -v

# Run specific test file (available: test_oauth.py, test_security.py, test_timesheet_list.py)
pytest tests/test_oauth.py -v

# Run with coverage (if pytest-cov installed)
pytest tests/ -v --cov=kimai_mcp
```

### Code Formatting and Linting
```bash
# Format code with black
black src/ tests/

# Run linting with ruff
ruff check src/ tests/

# Fix linting issues automatically
ruff check --fix src/ tests/
```

### Running the Server

There are two server types:

```bash
# 1. LOCAL MCP SERVER (for Claude Desktop)
python -m kimai_mcp --kimai-url=https://your-kimai.com --kimai-token=your-token
# or: kimai-mcp --kimai-url=... --kimai-token=...

# 2. STREAMABLE HTTP SERVER (for Claude.ai Connectors, OAuth 2.1 since v2.12.0)
python -m kimai_mcp.streamable_http_server --users-config=./config/users.json
# or: kimai-mcp-streamable --users-config=./config/users.json
# Production (behind HTTPS reverse proxy):
kimai-mcp-streamable --users-config ./config/users.json \
  --public-url https://mcp.example.com --trusted-proxy 127.0.0.1 \
  --oauth-state-file ./config/oauth_clients.json --disable-legacy-slugs
```

| Server | Command | Protocol | Use Case |
|--------|---------|----------|----------|
| Local | `kimai-mcp` | MCP Stdio | Claude Desktop local |
| Streamable | `kimai-mcp-streamable` | HTTP Streamable + OAuth 2.1 | Claude.ai Connectors |

Notes:
- The SSE server (`sse_server.py`, command `kimai-mcp-server`) was **removed in v2.16.0**. It had been non-functional since v2.12.0 (broken transport wiring, and the SSE transport is no longer part of the MCP specification). The SDK still ships `mcp.server.sse`, so this was dead code in this project, not a forced removal.
- `--kimai-user` / `KIMAI_DEFAULT_USER` is deprecated: accepted but ignored (warning is logged). Use the `user_scope` parameter of the tools instead.
- The streamable server serves an OAuth-protected `/mcp` endpoint (DCR + PKCE, login form at `/oauth/login` with user slug + `auth_secret`). The legacy `/mcp/{slug}` endpoints still work but are deprecated and can be disabled with `--disable-legacy-slugs`.
- `users.json` schema (see `src/kimai_mcp/user_config.py`): per slug `kimai_url`, `kimai_token`, optional `ssl_verify`, optional `auth_secret` (env override: `KIMAI_USER_<SLUG>_AUTH_SECRET`), optional `oidc_identity`. Slugs must match `^[a-zA-Z0-9_-]+$`; keys starting with `_` are comments. The former `kimai_user_id` field was removed and is ignored when present. With `--auto-provision`, users that are *not* in this file are added at runtime and exist only in memory unless `--provision-store` is set.

## Releasing a New Version

**CRITICAL: Always update version numbers in BOTH files before creating a release tag!**

### Version Files

| File                         | Line | Example                 |
|------------------------------|------|-------------------------|
| `pyproject.toml`             | 7    | `version = "2.11.2"`    |
| `src/kimai_mcp/__init__.py`  | 3    | `__version__ = "2.11.2"`|

### Release Steps

```bash
# 1. Update version in BOTH files (must match!)
# Edit pyproject.toml: version = "X.Y.Z"
# Edit src/kimai_mcp/__init__.py: __version__ = "X.Y.Z"

# 2. Commit version bump
git add pyproject.toml src/kimai_mcp/__init__.py
git commit -m "chore: Bump version to X.Y.Z"
git push origin main

# 3. Create and push tag
git tag vX.Y.Z
git push origin vX.Y.Z

# 4. Create GitHub Release from tag
# PyPI deployment triggers automatically via .github/workflows/publish.yml
```

### Common Pitfall
If PyPI deployment fails with "version already exists", the version numbers in the code files were not updated before tagging. Fix by updating both files, committing, and re-creating the release.

## Architecture Overview

### Core Components

1. **MCP Server (`server.py`)**: Local stdio server that handles MCP protocol communication and tool registration. **Uses consolidated tools (12 tools instead of the original 73)**: `entity`, `timesheet`, `timer`, `rate`, `team_access`, `absence`, `calendar`, `meta`, `user_current`, `analyze_project_team`, `config`, `comment`. Also contains the shared helpers used by both transports: `format_api_error()` (status code + validation details, permission hint on 403), `error_result()` (`CallToolResult(is_error=True)`) and `tool_result()` (wraps a handler's content list, required since SDK 2.x no longer wraps bare returns).

2. **Streamable HTTP Server (`streamable_http_server.py`)**: Multi-user remote server for Claude.ai Connectors. A 401 anywhere in a tool call (the client sets `unauthorized`, also when the tool reported the failure as text) marks the session (`token_rejected`); `_ensure_session` replaces it on the next request, once, under a lock per user, and every legacy-route request goes through it too (it also records the use the idle sweep reads). A 404 there counts toward the IP block whether or not the slug is configured: a slug is a credential on that route. A failed start is not tried again for `INIT_RETRY_SECONDS`. Never tear a session down inside its own tool call: that cancels the task group running the call, which then never answers. A replaced session is retired in a task of its own (`_retire_session`) that waits until the user's running requests are answered: one session manager serves all MCP sessions of a user. Requests go through `UserMCPSession.handle_request`, which counts each until its response is written; counting tool calls was not enough, because the SDK writes a result after its handler returned (a GET, the notification stream, is not counted). Routes the OAuth-protected `/mcp` endpoint (token subject = user slug) and the deprecated legacy `/mcp/{slug}` endpoints to per-user MCP sessions. Includes rate limiting, security headers, enumeration protection and trusted-proxy handling.

3. **OAuth Provider (`oauth.py`)**: Embedded OAuth 2.1 authorization server (Dynamic Client Registration, mandatory PKCE S256, HTML login form at `/oauth/login` with user slug + `auth_secret`, opaque access tokens ~1h / refresh tokens ~30 days, in-memory token store, optional client persistence via state file).

3a. **Automatic provisioning (`provisioning.py`)**: Optional (`--auto-provision`, off by default). Resolves a verified OIDC identity to an existing Kimai user and has Kimai mint that user's personal API token, so a user never has to be pre-declared in `users.json`. Hooks into exactly one place (the `match is None` branch of `oauth.py::handle_oidc_callback`) and returns the same `(slug, UserConfig)` shape as `get_user_by_oidc_identity()`, so every failure mode falls through to the pre-existing generic 403. Needs the `kimai-plugin/ApiTokenBundle` plugin on the Kimai server (core Kimai can only *delete* access tokens via the API) and an admin token with `api-token_other_profile`.
   - Matching runs strongest-rule-first and **aborts on ambiguity instead of guessing**, because a wrong match hands one employee another employee's token. The `/api/users/me` check on the minted token guards against a wrong *token*, not a wrong *match*, which is why the two name-based heuristics are behind `--provision-match fuzzy`.
   - Provisioned users are in-memory by default (like the OAuth tokens); `--provision-store FILE` persists them, `0600`, hand-written config always wins.
   - `UsersConfig.load(allow_empty=True)` and the softened `initialize_users()` check exist for this feature: a "sign in and nothing else" deployment has no users until someone signs in.
   - **`--provision-allowed-domains` bounds which identities may be onboarded.** Every rule except the two `exact` ones compares the address *local part* against Kimai usernames and aliases, so it is blind to the domain. With a multi-tenant issuer that makes `name@anywhere.example` match the Kimai user `name` as the single candidate, which the ambiguity guard cannot catch because there genuinely is only one. Unset keeps the old behaviour and warns at startup.
   - The admin token needs **`view_user`** as well as `api-token_other_profile`: `GET /api/users` carries its own `IsGranted`. `check_prerequisites()` probes both, because a token missing the first used to pass startup and then fail on every callback.
   - `UsersConfig.provisioned_slugs` separates runtime-created users from declared ones. Only the former may be forgotten and re-minted, which is what `_forget_credentials` does when Kimai answers 401 (in the tool call that saw it, and when a session start is refused); the idle sweep in `_security_cleanup_loop` only releases sessions. A forgotten user's OAuth tokens stop verifying (`oauth.py::_subject_gone`), so the client signs in again. Without that split the persistent store could never recover from a revoked token, and sessions grew without bound.

4. **User Configuration (`user_config.py`)**: Multi-user configuration (`users.json` or env vars) with slug validation and per-user `auth_secret` support.

5. **Kimai API Client (`client.py`)**: HTTP client wrapper using httpx for all Kimai API interactions. Handles authentication, request formatting, response parsing and pagination (`get_timesheet_page`: one page plus Kimai's `X-Total-Count`/`X-Total-Pages`; `get_timesheets`: every page). GET requests are retried on 429/502/503 and on a connection that broke after it was established (not on a refused connection, a timeout, a 504, or a `Retry-After` above 10 s, in seconds or as an HTTP date: each would fail the same way again) (`RETRY_DELAYS`); writes never are, because a write that timed out may have reached Kimai. Error log lines carry the query string only, never a request body (a user create holds `plainPassword`); `server.redact_secrets` masks the tool arguments the stdio server logs.

6. **Data Models (`models.py`)**: Pydantic models for type-safe data structures representing Kimai entities (timesheets, projects, users, comments, etc.). Every text field of a read model is joined to one line when parsed, except the model's `multiline_fields` (descriptions, comments, meta and preference values); request models (`*Form`, `*Filter`) are left alone. `text.py` holds `one_line` and the renderers (`quoted` for free text, `value_text` for a value in a `name=value` list, `label_text` for a name in a `name (#id)` row label: JSON, lossless, invisible characters escaped; the last two quote anything beyond ASCII but letters, digits, numbers and currency signs whose compatibility form holds no separator, a few modifier letters that are part of words, and combining marks right after a letter (`text._shown_as_is`), because Unicode has look-alikes of `,` `=` `#` `/` that normalization does not fold, and free text is quoted when its first character could be a quote). Together they keep text a Kimai user writes (an alias, an account number, a comment) from posing as another record or field in line-based output; a new free-text field goes into `multiline_fields` and is rendered with `quoted`. `tests/test_read_coverage.py::test_no_text_field_starts_a_line_of_its_own` puts a line break into every string of every read surface, so a render site that forgets `quoted` fails.

7. **Security Utilities (`security.py`)**: Rate limiting (token bucket), security headers middleware, enumeration protection, trusted-proxy-aware client IP extraction.

8. **Consolidated Tools (`tools/` directory)**:
   - `entity_manager.py`: Universal CRUD operations for all entities (`entity` tool)
   - `timesheet_consolidated.py`: All timesheet operations AND timer management (`timesheet` + `timer` tools)
   - `rate_manager.py`: Rate management across entities (`rate` tool)
   - `team_access_manager.py`: Team member and permission management (`team_access` tool)
   - `absence_manager.py`: Complete absence workflow (`absence` tool)
   - `calendar_meta.py`: Calendar, meta field and current-user operations (`calendar`, `meta`, `user_current` tools)
   - `comment_tool.py`: Project/customer comments - list/create/delete/pin (`comment` tool, Kimai 2.57+)
   - `config_info.py`: Server configuration info (`config` tool)
   - `project_analysis.py`: Advanced project analytics (`analyze_project_team` tool)
   - `user_discovery.py`: Shared helper to resolve accessible users (teams-first, parallel fetching)
   - `batch_utils.py`: Parallel batch operation utilities (asyncio.gather)
   - `absence_analytics.py` / `timesheet_analytics.py`: Calculation helpers for absence/timesheet statistics
   - `dates.py`: Strict `YYYY-MM-DD` parsing (`parse_iso_date`, `day_start`, `day_end`, `today`) shared by the absence and calendar tools
   - `validation.py`: JSON Schema helpers shared by the registry and a tool's own check (`close_objects`, cached `validator_for`, `check`)

### Key Design Patterns

1. **Action-Based Tools**: Tools use action parameters instead of separate tools (e.g., `entity` tool with `action: "create"` vs separate `create_entity` tool).

2. **Universal Entity Handler**: Single tool handles CRUD operations for all entity types using `type` and `action` parameters.

3. **Smart User Selection**: Tools like `timesheet` and `absence` implement intelligent user scope selection with `user_scope` enum ("self", "all", "specific"). Operations with `user_scope="all"` run their per-user API calls in parallel.

4. **Consolidated Error Handling**: Unified error handling patterns across all consolidated tools. API errors returned to the MCP client include the HTTP status code and validation details; 403 responses include a permission hint (Kimai 2.57/2.58 tightened API permissions).

5. **Flexible Configuration**: Supports CLI arguments, environment variables, and .env files.

### MCP SDK 2.x contract (since v2.16.0)

The project requires `mcp>=2.0,<3` and therefore speaks protocol revision **2026-07-28** while still serving every earlier revision from the same server. What that means when touching either transport:

- Handlers are registered through the `Server(...)` **constructor** (`on_list_tools=`, `on_call_tool=`). The v1 decorators (`server.list_tools()(...)`) no longer exist.
- Handlers receive `(ctx: ServerRequestContext, params)` and must return a **result object**: `ListToolsResult(tools=...)` and `CallToolResult(...)`. A bare list is no longer wrapped, which is what `tool_result()` in `server.py` is for.
- Protocol model fields are snake_case (`input_schema`, `is_error`). camelCase still works when *constructing* a model (the SDK sets `alias_generator=to_camel`), but **attribute access** must use the snake_case name.
- Raising an exception no longer produces `is_error=true` automatically. Both transports catch `ToolError`/`KimaiAPIError`/`Exception` and return `error_result(...)` explicitly.
- `StreamableHTTPSessionManager` and the whole `mcp.server.auth.*` surface used by `oauth.py` are unchanged from 1.x, so the OAuth server needed no porting. `StreamableHTTPSessionManager` did gain `session_idle_timeout`, which defaults to `None` (sessions are then never reclaimed) and is set to 30 minutes here.
- **SDK 2.x no longer validates tool arguments server-side.** 1.x ran `jsonschema.validate(arguments, tool.inputSchema)` before the handler and answered `Input validation error: ...`; in 2.x jsonschema is client-side only. `tools/registry.py::validate_arguments` restores it, which matters because the Pydantic forms ignore extras, so an unvalidated typo would otherwise become an empty PATCH reported as success. The registry also **closes every input object** of every tool (`_build` -> `validation.close_objects`: `additionalProperties: false` on the root and everything below `properties`/`items` and in every `anyOf` alternative), so a misspelt filter or field is an input error, not a silently ignored key. `dispatch_tool` validates with a validator built once per registered tool (`validate_call`: the tool's own check from `registry._CHECKS`, then `_tool_validator` over `_closed_schema`, both cached; `_integers` reads the same schema; `validate_arguments` checks an ad-hoc `Tool`'s schema alone, without the tool's own check): `jsonschema.validate()` re-checks the schema against the meta-schema on every call, about 70 ms for the entity tool. A `ValidationError` of a request model (`*Form`, `*Filter`) is turned into a `ToolError` naming the field in the spelling the tool's schema declares. After validation, `_integers` turns integral floats into ints wherever the schema says integer: JSON Schema accepts `1.0`, which would reach Kimai as `/timesheets/1.0`.
- **No combinator at the root of a tool's schema; one schema for clients and server.** The Anthropic API refuses `allOf`/`anyOf`/`oneOf` at the root of an `input_schema` (issue #38: the entity tool's root `allOf` made Claude clients drop the tool, or flatten it themselves and lose the per-type fields). What depends on another key than its own therefore lives in the tool's own check, which `validate_call` runs before the schema (`registry._CHECKS`). The entity tool's `data` is an `anyOf` with one closed alternative per type and write action, in the order of `entity_manager.data_slots()`, each labelled `type=customer, action=create|update: ...`; `check_entity_call` validates `data` against the alternative the call's type and action select (so a wrong key is named against that type's fields, not reported as fitting none of them), refuses `data` on any other action, and answers a write in `UNSUPPORTED_WRITES` with its reason. `id` for get/update/delete is the handler's check. `_integers` merges the alternatives' types. `tests/test_mcp_protocol.py` fails on any root combinator; `tests/test_schema_closure.py` requires `check_entity_call` to validate against exactly the alternative clients are shown and every entity write to have exactly one alternative or a reason; tests find an alternative by its position in `data_slots()`, never by its label text.
- `tests/test_mcp_protocol.py` drives both transports through a real in-memory `Client` session (handshake, `tools/list`, `tools/call`, `is_error`). Run it after any SDK bump: it is the test that catches a removed or renamed SDK API, which a handler-level unit test cannot (see issue #21).

### Authentication Flow
- API token passed via configuration
- Token included in all HTTP requests as X-AUTH-TOKEN header
- Optional default user ID for operations requiring user context

### Consolidated Tool Pattern
Each consolidated tool follows this structure:
1. Action routing based on `action` parameter
2. Input validation using Pydantic models
3. Entity-specific handler delegation (for entity tool)
4. API call through the Kimai client
5. Response transformation to MCP-compatible format
6. Unified error handling with descriptive messages

### Tool Migration
- **Original**: 73 individual tools with separate functions
- **Consolidated**: 12 multi-action tools with parameterized operations (entity, timesheet, timer, rate, team_access, absence, calendar, meta, user_current, analyze_project_team, config, comment)

## API Documentation & Compliance

### API Reference
- **Online Documentation**: https://www.kimai.org/documentation/rest-api.html
- **Schema sources** (what the audit script below reads): `config/packages/nelmio_api_doc.yaml` and `src/Entity/*.php` in [kimai/kimai](https://github.com/kimai/kimai) at the matching tag.
- A locally exported `api_documentation.json` may exist outside the repository; treat any such export as a snapshot of the version it was taken from, not as current truth. `api_documentation.json` is gitignored.

Tracked against **Kimai 2.78.0** (2026-12-27). The server keeps working against older instances; features that need a specific version are marked as such in the tool schemas.

### Checking API compliance

Every hop between Kimai and the text a tool returns is checked mechanically. A field or filter can get lost at each one, and PR #34 (timesheet meta fields: parsed, writable, but never printed and not filterable) was one instance of a gap nobody had a check for.

| Hop | Check | Runs |
|---|---|---|
| Kimai response -> model | `scripts/audit_api_models.py`, fields | after every Kimai release (needs `gh`) |
| Kimai route -> client method: response model, query parameters, allowed values, deprecated routes, unused routes | `scripts/audit_api_models.py`, endpoints | after every Kimai release |
| Model -> tool output | `tests/test_read_coverage.py` | CI |
| Tool write -> tool read (what can be written must be readable) | `tests/test_read_coverage.py` | CI |
| Tool filter argument -> client call; schema enums vs. client Literals | `tests/test_filter_coverage.py` | CI |
| What a real instance sends | `scripts/verify_against_kimai.py` | by hand, read-only |

```bash
# 1. Offline: client + models vs. Kimai's own sources (needs the gh CLI only;
#    --source PATH reads a local checkout instead)
python scripts/audit_api_models.py 2.78.0

# 2. Online: what a real instance actually sends. GET requests only, safe
#    against production. Credentials come from the environment, never the repo.
KIMAI_URL=https://kimai.example.com KIMAI_API_TOKEN=... python scripts/verify_against_kimai.py
```

The audit derives each response schema from the serializer groups (properties, class- and method-level `VirtualProperty`, and the traits an entity uses, so `color` and the budget fields are covered). It reads `src/API/*Controller.php` for the routes and parses `client.py` with `ast`, so it notices when a client method parses a route into the wrong model (`/users/me` is `UserEntity`; it used to be parsed as `User`, which dropped roles, teams and preferences), cannot send a query parameter, types a fixed-value parameter (`orderBy: 'id|name|customer'`) with a different value set, or calls a route Kimai marks deprecated. It also compares `models._DURATION_ALTERNATIVES` verbatim with the `$patterns` array in `src/Validator/Constraints/Duration.php`.

The two tests are differential: each field (or filter) is changed on its own and the output (or the client call) must change. That needs no knowledge of how a renderer formats a value, so booleans, nested objects and seconds shown as hours are covered alike. A new model field, client getter or filter field fails CI until it is rendered or reachable, or excused.

Deliberate exceptions live in tables with a reason each: `EXPECTED_UNMODELLED`, `EXPECTED_SHAPES` (a model a client method parses besides the route's declared schema, keyed by method and route), `EXPECTED_UNSENT`, `EXPECTED_UNUSED`, `EXPECTED_DEPRECATED_USE` in the audit, `NOT_RENDERED`, `WRITE_ONLY`, `NO_SURFACE` in `test_read_coverage.py`, `NOT_EXPOSED` in `test_filter_coverage.py`. A stale entry fails for `EXPECTED_SHAPES`, `EXPECTED_UNSENT`, `EXPECTED_UNUSED`, `EXPECTED_DEPRECATED_USE`, `NOT_RENDERED` and `NOT_EXPOSED` (an excused field that is in fact rendered or reachable). `NO_SURFACE` may not name a covered getter, and `WRITE_ONLY` must name real form fields, but neither notices when Kimai starts sending a field back; `EXPECTED_UNMODELLED` has no staleness check. Extend a table rather than weakening a check. `tests/test_doc_examples.py` validates every documented tool call in the README and `examples/` against the schemas.

### API Version Update (December 2024)

The following new API fields have been implemented:

#### New Fields Added
| Entity | Field | Type | Description |
|--------|-------|------|-------------|
| **Timesheet** | `break` | integer | Break duration in seconds. **Conditional:** Kimai only puts this field on the API form when 'Break time' is enabled (Settings > Timesheet). On an instance with it off, sending `break` fails the whole request with `This form should not contain extra fields.`; `format_api_error()` explains that. |
| **Project** | `metaFields` | array | Custom meta fields for projects |
| **Activity** | `metaFields` | array | Custom meta fields for activities |
| **Customer** | `metaFields` | array | Custom meta fields for customers |
| **Invoice** | `overdue` | boolean | Whether the invoice is overdue |

#### Removed Fields
- `TagEntity.color-safe` - no longer part of the tag schema. Note that `color-safe` still exists on customers, projects, activities, users and the embedded team stubs; it is `color` with a fallback applied and is deliberately not modelled (see `models.py` and the audit scripts).

#### Endpoint Changes (Work Contract)
| Old Endpoint | New Endpoint | Description |
|--------------|--------------|-------------|
| `DELETE /api/work-contract/approval/{user}/{month}` | `DELETE /api/work-contract/unlock/{user}/{month}` | Renamed endpoint |
| - | `DELETE /api/work-contract/lock/{user}/{month}` | **NEW:** Lock months for user |

The `entity` tool now supports both `lock_month` and `unlock_month` actions for user entities.

### v2.12.0 Additions

- **`comment` tool** (12th tool, `tools/comment_tool.py`): Comments on projects and customers - actions `list`, `create`, `delete`, `pin` (toggle). Requires **Kimai 2.57+**. Markdown is supported in messages; pinned comments are listed first.
- **`meta` tool supports `invoice`** (requires **Kimai 2.56+**). Special case: invoice meta fields are sent in a SINGLE request containing all fields (`update_invoice_meta`); all other entity types still use one request per field.
- **OAuth 2.1** for the streamable HTTP server (see `oauth.py` and the server section above).

### Kimai 2.71 - 2.78

Source: the release notes and a diff of `src/API`, `src/Form`, `src/Entity`, `src/Validator` and `UPGRADING.md` between the tags, plus calls against a real 2.78.0. `scripts/audit_api_models.py 2.78.0` is clean.

| Kimai | Change | Implementation |
|-------|--------|----------------|
| 2.78 | API tokens are stored as SHA-256 hash ([#6421](https://github.com/kimai/kimai/pull/6421)): `AccessToken::getToken()` is gone, the plain value exists only on the instance that created it. Existing tokens are hashed by the migration and keep working. **The migration cannot be reverted** | `ApiTokenBundle` 1.0.1 returns the value it generated instead of reading it back. 1.0.0 answered 500 *after* the commit: new token saved, old one deleted, nothing handed out. `_outdated_bundle()` detects that combination: `check_prerequisites()` logs it, `provision()` refuses to mint |
| 2.78 | `PATCH /api/users/{id}` has no `email` field for the token's own account ([#6439](https://github.com/kimai/kimai/pull/6439)); a request with it is a 400 even when the value is unchanged. Other users as before | Named in the user `data` schema and in the extra-fields hint of `format_api_error()` |
| 2.77 | Session-authenticated writes need `Sec-Fetch-Site` or `X-Requested-With` (CSRF) | Not affected: this client sends a token |
| 2.77 | `IS_AUTHENTICATED_FULLY` on most writes | Not affected: a token login counts as full authentication, only remember-me sessions do not |
| 2.76 | Meta fields and preferences whose name starts with a single `_` are internal: writes answer 403 `Cannot modify internal field` | No code change; Kimai's message is passed on |
| 2.75 | Negative durations are refused on core forms (`break`, `timeBudget`); plugins opt in with `allowNegative` | `_DURATION_ALTERNATIVES` without the sign; a negative int is refused with a message |
| 2.75 | The user gets an email for every API token created or deleted ([#6390](https://github.com/kimai/kimai/pull/6390)) | Provisioning with `replaceExisting` triggers both; documented in the plugin README |
| 2.74 | `GET /users`, `/customers`, `/projects`, `/activities`, `/teams` accept `page`/`size` ([#6363](https://github.com/kimai/kimai/pull/6363)); without them they still return everything | `EXPECTED_UNSENT` in the audit |
| 2.74 | Meta field values are validated on write (400 with the reason) | No code change |

### Kimai 2.67 - 2.70

Source: the release notes of 2.67.0 to 2.70.2 and a diff of `src/API`, `src/Entity`, `src/Form` and `config/packages/nelmio_api_doc.yaml` between the tags. `scripts/audit_api_models.py 2.70.2` is clean. Server-side duration parsing is unchanged: the 2.68 "integers below 10 are hours, others minutes" rule is a frontend `parse_mode` of `DurationType` and does not touch the API.

| Kimai | Change | Implementation |
|-------|--------|----------------|
| 2.68 | `PATCH /api/invoices/{id}` (`InvoiceApiEditForm`: `comment`, `status`, `paymentDate` as `Y-m-d`, `metaFields`; permission `edit_invoice`) ([#6184](https://github.com/kimai/kimai/pull/6184)) | `entity type=invoice action=update`, `client.update_invoice()`, `InvoiceEditForm`. Meta fields stay with the `meta` tool (`/custom-fields`) |
| 2.68 | Invoice `paymentDate` is serialized as `Y-m-d` instead of a date-time (BC) | `Invoice.payment_date` is a `date`; a date-time from older Kimai is cut to its date part |
| 2.68 | `systemAccount` and `requiresPasswordReset` are on the user PATCH form only with the `roles` permission (was `password`) | Conditional-fields table below; field notes in the user `data` schema |
| 2.68 | Timesheet PATCH puts `user` on the form only with `edit_other_timesheet` (was `edit` on the record) | Conditional-fields table below |
| 2.68 | `GET /api/teams/{id}` checks `view` on that team | No code change; a 403 carries the permission hint |
| 2.67 | `GET /api/timesheets/recent` caps `size` at 100 (#6171) | `timer action=recent` (which now reads this endpoint) declares `maximum: 100` |
| 2.70 | Preferences whose normalized name starts with `__` (internal ones) are refused with 403 via the API | No code change |

### Kimai 2.66 (implemented in v2.18.0)

Source: `gh api repos/kimai/kimai/compare/2.65.0...2.66.0`, UPGRADING.md and PRs #6103, #6131, #6139, #6140, #6141, #6143. Nothing in 2.17.x crashed against 2.66; the changes are about what a response *omits* and about new routes.

| Kimai | Change | Implementation |
|-------|--------|----------------|
| 2.66 | Timesheet `rate`, `internalRate` (group `Timesheet_Rate`) and, on entity responses, `fixedRate`, `hourlyRate` (`Timesheet_Entity_Rate`) are **omitted per record** unless the token holds `view_rate_own_timesheet` resp. `view_rate_other_timesheet` (`src/API/Serializer/RateExclusionStrategy.php`). The default `ROLE_USER` has neither. Applies to every timesheet endpoint incl. `/active`, `/recent`, stop/restart/duplicate and the new favorites | `TimesheetEntity.rate` defaults to `None` (was `0.0`) so "stripped" and "zero" stay distinguishable; `_handle_timesheet_get` prints `Rates: not visible to this token (...)` when all four are absent. The `Rate` model of the `/rates` endpoints is a different class and untouched |
| 2.66 | `budget`, `timeBudget`, `budgetType` moved from `*_Entity` to `Budget_Money` / `Budget_Time` (`src/Entity/BudgetTrait.php`) and are now in the **collection** responses of customers, projects and activities too, per record, only where the token holds the `budget` resp. `time` permission (`BudgetExclusionStrategy.php`) | No parse change (all three were Optional). `entity ... list` output now includes the budget lines. Stale "entity only" comments in `models.py`, the `filters.full` schema text and `test_customer_fields.py` corrected. **Absence is a permission signal, not a bug**. The fields come from a PHP trait (`BudgetTrait`), which `audit_api_models.py` now resolves |
| 2.66 | Project `lockedUntil` (`DateTimeImmutable<'Y-m-d'>`, group `Default`, so in listings too). Timesheets whose `begin` is on or before that calendar day are refused: `TimesheetVoter` (create/start/stop/duplicate/edit/delete -> **403**, admins included; a *running* record stays editable so its begin can be moved) and `TimesheetProjectLockedValidator` (**400** `The project is locked until %date%, please choose a later date.`, code `kimai-timesheet-project-locked-01`, path `begin_date`). Compared by `Ymd` integer, timezone-independent. `ProjectQuery` gained orderBy `project_locked_until`, but that is the UI's sort key: the API's `orderBy` stays `id\|name\|customer` (strict) | `Project.locked_until` (`date`), `ProjectEditForm.locked_until` (`str`, verbatim), `lockedUntil` in the project `data` schema, `Locked Until:` line in `serialize_project`. `format_api_error()` hints on the 400 text and on every 403. **Same per-action date format as `start`/`end`**: `ProjectEditForm.php` copies the controller's `date_format` option into the `lockedUntil` field, and `ProjectController` passes `DATE_ONLY_FORMAT` on POST but `DATE_FORMAT` on PATCH |
| 2.66 | `DELETE /api/invoices/{id}` (`delete_invoice`, 204) ([#6141](https://github.com/kimai/kimai/pull/6141)) | `client.delete_invoice()`, `InvoiceEntityHandler.delete()` (was a hard error), `invoice` removed from `non_deletable` and added to the `batch_delete` map |
| 2.66 | `GET /api/favorites/timesheets` (`TimesheetCollectionExpanded`), `POST` / `DELETE /api/favorites/timesheets/{id}` (204; idempotent). Need `start_own_timesheet` and ownership ([#6143](https://github.com/kimai/kimai/pull/6143)) | `timer` actions `favorites`, `favorite`, `unfavorite`; client `get_favorite_timesheets()`, `add_favorite_timesheet()`, `remove_favorite_timesheet()`. Rows are Expanded like `/timesheets/active` (issue #24 pattern) |
| 2.66 | Invalid forms on customer/project/activity POST/PATCH and on rate POST answer **400** instead of 200-with-form | No change; `KimaiAPIError` already carried the details either way |
| 2.66 | Routes flagged `x: internal`: `POST /api/projects/{id}/duplicate`, `POST/DELETE /api/dashboard/widgets[/{widget}]`, `DELETE /api/users/roles/{id}`, `DELETE /api/invoices/documents/{id}`, `DELETE /api/invoices/templates/{id}` | **Deliberately not implemented.** Internal routes back the Kimai UI and may change without notice |

`scripts/verify_against_kimai.py` gained read-only probes for `/timesheets` (rate presence, `None` when stripped), `/projects` (`lockedUntil` on every row) and `/favorites/timesheets`, and version-gates the "budget stays out of listings" assertion that 2.66 made false.

### Kimai 2.62 - 2.65 (implemented in v2.16.0)

| Kimai | Change | Implementation |
|-------|--------|----------------|
| 2.63 | Customer gained `language` and `invoiceEmail` ([#5857](https://github.com/kimai/kimai/pull/5857), [#5855](https://github.com/kimai/kimai/pull/5855)) | `Customer` / `CustomerEditForm` in `models.py`, `entity` customer schema (its `data` object is `additionalProperties: false`, so an unlisted field cannot be sent), `serialize_customer()` |
| 2.62 | `GET /api/customers` accepts `full=0\|1` for the detail set | `CustomerFilter.full`, exposed as the boolean `filters.full` on `entity type=customer action=list`. Needs the `details_customer` permission; **without it Kimai silently returns the short form instead of a 403**, so absent detail fields are not necessarily a bug |

**Which customer fields come back where** (serializer groups in `src/Entity/Customer.php`, read at 2.65.0 - getting this wrong is easy and silent):

| Serializer group | Endpoint | Fields |
|---|---|---|
| `Default` | every response, plain listing included | id, name, number, comment, visible, billable, company, country, currency, timezone, phone, fax, mobile, homepage, **language**, **metaFields** |
| `Customer_Details` | listing **with `full=1`** | `vatId`, `addressLine1`-`3`, `postCode`, `city` |
| `Customer_Entity` | `get` / `create` / `update` only | the details above plus `contact`, `address`, `email`, **`invoiceEmail`**, `buyerReference` (and up to 2.65: `budget`, `timeBudget`, `budgetType`) |
| `Budget_Money` / `Budget_Time` (2.66+) | every response incl. listings, **per record** | `budget`, `timeBudget`, `budgetType`, only where the token holds the `budget` resp. `time` permission for that customer; missing means "not permitted", not "not set" |

So `full=1` is **not** what surfaces `language` (that is `Default`) and **cannot** surface `invoiceEmail` (that is entity-only). `invoiceTemplate` and `invoiceText` are writable but never serialized back.
| 2.65 | Removing a team's customer/project/activity access additionally requires `IsGranted('permissions', ...)` on that entity | No code change; `team_access action=revoke` (handler `_handle_revoke_access`) can now return 403 where 2.64 succeeded. The permission hint in `format_api_error()` covers it |
| 2.63 | WorkContract preferences are guarded more strictly | No code change; `entity type=user action=set_preferences` can fail with 403 (not only 404) on instances where the token lacks the work-contract permission |
| 2.65 | `GET /api/tags` (plain string array) formally flagged deprecated | Already avoided: `client.get_tags_full()` uses `/tags/find`, and that is what the `entity type=tag` handler calls |
| 2.63 | POST on customer/project/activity applies Kimai defaults instead of `null` | No change needed; fields the tool omits now come back with the server default |
| 2.63 | Timesheet pagination got a stable id tie-breaker | No change needed; makes paging (`get_timesheets`, `page` on the listing) reliable across pages |

### Compliance Status
All consolidated tools have been analyzed for API compliance. Key findings:

#### ✅ Fully Compliant Tools
- `rate` - Rate management (all entities)
- `user_current` - Current user operations
- `absence` - Absence management (date format issues fixed)
- `timesheet` - Break field support added
- `entity` - metaFields support for Projects, Activities, Customers

#### ✅ Tools with Issues (Now Fixed)
- `calendar` - CalendarEvent model added, method calls corrected
- `entity` - Method name mismatches resolved, metaFields support added
- `timesheet` - Meta field update logic fixed, break field added (conditional, see above)
- `team_access` - Invalid teamlead parameter handling corrected
- `timer` - Timezone and tags handling improved
- `analyze_project_team` - DateTime parameter conversion fixed

#### ✅ User Preferences / Work Contract (v2.10.0)
The `entity` tool now supports `set_preferences` action for user entities, enabling work contract configuration:

| Preference | Description | Format |
|------------|-------------|--------|
| `work_contract_type` | Contract type | `"week"` or `"day"` |
| `hours_per_week` | Weekly hours (type=week) | Seconds (144000 = 40h) |
| `work_monday`..`work_sunday` | Daily hours (type=day) | Seconds (28800 = 8h) |
| `work_days_week` | Work days | `"1,2,3,4,5"` (1=Mon) |
| `holidays` | Vacation days/year | `"30"` |
| `public_holiday_group` | Holiday group ID | `"1"` |
| `work_start_day` / `work_last_day` | Contract period | `YYYY-MM-DD` |

**Example usage:**
```
entity type=user action=set_preferences id=5 preferences=[
  {"name": "work_contract_type", "value": "week"},
  {"name": "hours_per_week", "value": "144000"},
  {"name": "holidays", "value": "30"}
]
```

**Work Contract auto-initialization (Kimai ≥ 2.61.0):** As of Kimai server [PR #5894](https://github.com/kimai/kimai/pull/5894) (fixes issue [#5751](https://github.com/kimai/kimai/issues/5751)), the API auto-initializes work-contract preferences for users who never configured one in the UI. `set_preferences` now works out of the box, **no UI pre-configuration required**.
- On older Kimai (**< 2.61.0**), `set_preferences` returns 404 for un-configured users; configure the work contract once in the UI first (the tool returns a hint with the exact URL).
- Caveat: auto-init covers `work_contract_type`, `work_monday`..`work_sunday`, `public_holiday_group`, `holidays`, `work_start_day`, `work_last_day`, but **not** `hours_per_week`. For a week-based contract, set `work_contract_type="week"` first (separate request), then set `hours_per_week`.
- Since **Kimai 2.63** the work-contract preferences are guarded more strictly (2.63 security note "Make sure that WorkContract preferences are correctly guarded"), so a 403 here means the token lacks the work-contract permission, as opposed to the 404 that signals an un-initialized contract on Kimai < 2.61.0.

See `examples/usage_examples.md` for more detailed examples.

#### `timeBudget`: seconds on the way out, a duration string on the way in

`budget` / `timeBudget` / `budgetType` exist on customers, projects and activities. Kimai only puts them on the API form when the token holds the `budget` resp. `time` permission for that entity (`budget_project`, `time_project`, ...); without it the request fails with `This form should not contain extra fields.`, which `format_api_error()` explains. `timeBudget` means two different things depending on direction; getting it wrong is a factor of **3600**:

| Direction | Type | Unit |
|---|---|---|
| Response (`Customer_Entity` / `Project_Entity` / `Activity_Entity`) | integer | **seconds** |
| Request (`DurationType` in `src/Form/EntityFormTrait.php`) | duration string | a bare number is **decimal hours** |

The write path is `DurationType` → `DurationStringToSecondsTransformer` → `Duration::parseDurationString()` (`src/Utils/Duration.php`, read at 2.65.0). Any bare number takes the `is_numeric()` branch into `parseDecimalFormat()`, which multiplies by 3600. So `"2"`, `"2.0"`, `"2h"` and `"2:00"` all mean **two hours**, while `"7200"` means **7200 hours**, not the two hours a `get` reported as `7200`. Sending JSON `7200` instead of `"7200"` changes nothing (Symfony's `Form::submit()` casts every scalar to a string before any transformer runs), which is why only an explicit duration form (`H:MM:SS`) is unambiguous.

`models._normalize_duration` (a `BeforeValidator` on the three `*EditForm.time_budget` fields and on `TimesheetEditForm.break_duration`, which Kimai binds to the same `DurationType`) resolves this:

- an **int is seconds**, matching the read models, and is rendered as an unambiguous `H:MM:SS` colon duration before it goes on the wire, so a value from `action=get` can be written straight back;
- a **str keeps Kimai's duration format** unchanged, validated locally against the alternatives in `src/Validator/Constraints/Duration.php` so a malformed value says what is wrong instead of drawing a bare 400. A bare-digit string (`"7200"`) is rejected as ambiguous: Kimai would read it as hours, but it is what a caller produces by copying the seconds from a `get`. `""` passes through and clears the value, as it does in Kimai.

`_serialize_budget` prints both units (`Time Budget: 2.00 hours (7200 seconds)`) for the same reason.

#### 🔧 Remaining Limitations
- `calendar` tool no longer supports `year`/`month` parameters (use `begin`/`end` instead)
- `team_access` tool no longer supports `teamlead` parameter in `add_member` action
- `meta` tool updates one field per API call for customer/project/activity/timesheet (handles multiple fields by iteration); `invoice` is the exception and sends all fields in a single request
- `team_access` revoke actions need the `permissions` permission on the customer/project/activity since **Kimai 2.65**, on top of `edit` on the team; a token that could revoke on 2.64 may get a 403 now
- `entity type=user action=set_preferences` can fail with 403 (not only 404) since **Kimai 2.63** tightened the work-contract guard
- `filters.full` for customer listings needs the `details_customer` permission; without it Kimai returns the short form silently rather than an error
- A project's `start` / `end` / `orderDate` / `lockedUntil` (2.66+) take **a different format per action**: `YYYY-MM-DD` on create, but the full `YYYY-MM-DDTHH:MM:SS` on update, which answers `"Please enter a valid date."` to a date-only value. `ProjectController` binds the same form with `DATE_ONLY_FORMAT` on POST and the HTML5 `DATE_FORMAT` on PATCH; projects are the only entity where the two differ. Stated in the `entity` project schema
- `budgetType` cannot be reverted from `month` to a lifetime budget through the tool: Kimai's PATCH keeps missing fields (`clearMissing=false`), and the client drops `None` values, so `null` never reaches the form. Use the Kimai UI
- Since **Kimai 2.66** timesheet rate fields and the customer/project/activity budget fields are **optional per record** (permission-gated serializer groups). A tool output without them is expected for a plain-user token; do not "fix" the models by defaulting them to zero
- Timesheets in a project's locked period (`lockedUntil`, 2.66+) cannot be changed by anyone, the API included. The tool surfaces the 403/400 with a hint; the only way past it is to move the begin or change the project's lock date
- `timer` favorites need `start_own_timesheet` and work on the user's own records only; Kimai returns 403 otherwise
- An invalid **PATCH** on a timesheet, user or team is answered by Kimai with **HTTP 200** carrying the form-error envelope, not a 4xx (`new View($form, Response::HTTP_OK)`; customers and activities were moved to 400 in 2.66). `client._as_validation_envelope` turns such a body back into a `KimaiAPIError` so the error hints work on updates; do not "simplify" that check away
- In **punch-in/out tracking mode** the timesheet API form has no `begin` **and no `end`** field unless the token holds `view_other_timesheet` (`allow_begin_datetime` and `allow_end_datetime` both come from `PunchInOutMode::canUpdateTimesWithAPI`), and `allow_duration` is off on the API form. The tool therefore never sends a client-side `begin`; omitted means "now" on the server, which makes `timer action=start` work. Such a token still **cannot post a completed entry at all**, because that needs `end`: it can only start a timer and stop it later. An explicit `begin` or `end` is passed through and draws the extra-fields 400 with a hint
- `timesheet ... calculate_stats` reports **no overtime / working-time balance** (issue #30); every format carries `working_time_balance: null` plus `working_time_note` instead. The former `tracked_days * 8h` figure, clamped at zero, ignored the work contract. Kimai computes the balance only in the UI (`/{locale}/contract`, `ContractController` via `WorkingTimeService::getYear()` / `getYearSummary()`), and core contributes only the day-based mode: holidays, absences, carryovers, manual bookings and week-based targets come from the paid **WorkContractBundle** through `WorkingTimeYearEvent` / `WorkingTimeYearSummaryEvent` (that plugin also provides `/api/absences`, `/api/public-holidays` and the work-contract lock routes). No REST endpoint exists (checked at 2.66.0). Watch kimai/Paid-plugins#358 and #158, and the proposed core endpoint `GET /api/working-times/{id}/{year}` ([kimai/kimai#6219](https://github.com/kimai/kimai/pull/6219)) that would expose both via the same events. Do not reintroduce a local approximation
- `begin` / `end` of every `/timesheets` read (`timesheet action=list`, `timer action=recent`, `analyze_project_team`) must be **local time without an offset or `Z`**: Kimai's listing accepts only `Y-m-d\TH:i:s` and interprets it in the user's timezone. All three parse through `tools/dates.py::parse_local_datetime`, which rejects an offset with a `ToolError` instead of drawing a bare 400; a new reader of `/timesheets` should use it too. An `end` goes through `parse_local_end`: Kimai keeps records *started* at or before `end`, so a date alone means the end of that day (parsed as midnight it dropped the whole last day)
- `/api/timesheets` answers a page **past the end with 404**, not an empty list, and caps `size` at **500** (`BaseApiController::MAX_PAGE_SIZE`). `client.get_timesheets` (always every page) stops at `X-Total-Pages`, treats a 404 on page > 1 as the end, compares against the capped size and skips a record it has seen on an earlier page; without both, an exact multiple of the page size failed the listing and `size=1000` passed 500 rows off as complete. `timesheet action=list` reads exactly one page (`get_timesheet_page`, `full=true` so the rows name project, activity and user) and answers a page past the end with a sentence instead of an error. Only `calculate_stats` and `filters.meta` read every page (up to `MAX_STATS_RESULTS`); their rows are `TimesheetEntity`, named through `tools/lookups.py::record_names` (best effort, and only for what is printed: projects, the activities of the shown rows' projects, and users where `view_user` allows and other users' records were asked for; the client remembers a 403 from `GET /users` in `users_list_denied`), and the listing shows the requested page of the result
- Timesheet rows (`_describe_timesheet`, used by list, active, recent and favorites) are one line of date, times, hours, `customer / project (#id) / activity (#id)`, user and description, plus a line for `not billable` / `exported` / rates and one for tags and meta, each only when it applies. The listing for `user_scope=self`, and active, recent and favorites, omit the user: those return the token's own records only. User-written text cannot split a row: see the Data Models note (`multiline_fields`, `text.py`). `tests/test_read_coverage.py` still proves every field reaches the text
- Timesheet hours in stats and listings come from Kimai's **`duration`** (end - begin - break, rounded), not the wall-clock span; `worked_hours()` falls back to end - begin - break only when `duration` was not in the response (`model_fields_set`, since the model defaults it to 0). Absence statistics count a row as one day (half with `halfDay`), or, if it has an explicit `duration`, in hours only, with no fixed hours-per-day factor. In the stats JSON `working_days_count` / `avg_hours_per_day` stay calendar days; `person_days_count` / `avg_hours_per_person_day` are the per-person figures
- **Kimai lists only projects running today** unless the request says otherwise: `GET /api/projects` without `start`/`end` sets both to now, so finished and not yet started projects are missing even with `visible=3`. `entity type=project action=list` takes `filters.ignore_dates=true` (all dates) or `begin`/`end` (projects running at any time in that period). Kimai's own `start`/`end` cannot express a period (each means "running on that day" and both are ANDed), so the tool asks for all dates and compares each project's start/end itself
- `order_by` is a strict per-type list on the API (`orderBy: 'id|name|customer'` for projects); the UI's sort keys (`orderNumber`, `project_locked_until`, ...) answer 400. The filter models type it as a `Literal`, the audit compares those with Kimai, and the `entity` schema text is generated from them
- The `entity` tool's `filters` object is shared by all types. A key that does not apply to the requested type is ignored, and the result ends with a `Note: ignored filter(s) ...` line naming it
- `timesheet action=list` `filters.users` replaces `user_scope`/`user`: Kimai adds `user` to `users[]`, so sending both would mix the current user's records in. Without `view_other_timesheet` (or for unknown user IDs) Kimai ignores `user`/`users[]` and returns the caller's own records; `user=all` returns what the token may see (without `view_all_data`: its own and those of teams it leads); unknown project/activity/customer IDs are dropped together with the filter. The listing warns when the records show it (records of users, projects, activities or customers that were not requested, the customer taken from the Expanded project or from the project listing; only the caller's records for `all` or for several requested users, via `user_discovery.own_records_note`; when more pages exist, one `size=1` request for the caller alone must report the same total, since the next page may hold others). An empty result for `all` or for users other than the caller alone gets a note that the filter may have been ignored (the caller may simply have no records).
- `analyze_project_team` refuses a `specific` analysis that came back with someone else's records, and notes a `team` or `all` analysis made of the caller's records only. It lists users only for their names: `GET /users` needs `view_user` (super admins by default), so a failed lookup falls back to the team members' names (team scope) or to the caller's own name instead of failing the analysis; only a 401 propagates. `project_id` falls back to the project listing when the token may not open the project (`GET /projects/{id}` needs `view` on it, which a team lead has for its teams' projects only); the client remembers each refused project in `denied_project_views`, so a repeated analysis goes to the listing directly.
- `timesheet action=list` `filters.meta` (PR #34): Kimai's `name:value` search term compares with `LIKE '%value%'`, so the tool fetches the whole result (pages of 500, like `calculate_stats`), keeps exact case-insensitive matches and cuts the requested page out afterwards; paging Kimai's pre-filter would hide exact matches behind near-misses. Kimai serializes only *stored, visible* meta rows: a record saved before the field existed, or while it was hidden, arrives without the field, and the two cannot be told apart. Such a record is kept for `value: ""` (no server term is sent for an empty value, because Kimai's `name:""` misses values cleared to `''`), kept as Kimai's match when Kimai's term searched this value or any value, and left out when the value could not be expressed (fallback `name:*`); `_filter_by_meta` states each case in a note. A name Kimai's term cannot carry (whitespace or `:`, typically a UI label) is not searched at all; the note asks whether it is the internal name
- Every query parameter of the core routes is sendable by the client (audit) and reachable from a tool (`tests/test_filter_coverage.py`), except the `NOT_EXPOSED` / `EXPECTED_UNSENT` entries, each with its reason. A model a route returns besides its declared schema (`TimesheetExpanded` from `GET /timesheets?full=true`) is listed in the audit's `EXPECTED_SHAPES`
- The tool schemas are sent with every request; `tests/test_schema_closure.py` caps them at 32,000 characters (about 8k tokens; they were 41k). Describe what a field name does not say, once: the customer/project/activity `data` schemas are derived from their forms (`_customer_project_activity_data`) like the other types

### API Compliance Guidelines
When modifying tools:

1. **Date Formats**: Use ISO 8601 format with time components for date parameters
2. **Meta Fields**: API accepts one meta field per request (iterate for multiple fields) - except invoice meta, which takes all fields in a single request
   - `metaFields` is **never** part of a customer/project/activity POST/PATCH body. Kimai binds it there as a `MetaFieldsCollectionType` (keyed by name, `allow_add: false`), so the `[{"name", "value"}]` list is always refused with `This form should not contain extra fields.` `client._entity_form_payload` drops it; `BaseEntityHandler._saved_with_meta` writes each field via `update_*_meta` after the save (an update with nothing but `metaFields` skips the entity PATCH, `_updated_with_meta`) and reports a refused field as an error that names the saved entity's ID (`tests/test_entity_meta_fields.py`)
3. **Method Names**: Ensure client method names match actual API endpoints
4. **Data Models**: Verify Pydantic models match API schemas with proper aliases
5. **Parameter Validation**: Check API documentation for supported parameters
6. **Write schemas are closed**: every `data` schema is `additionalProperties: false` and `tools/registry.py::validate_arguments` enforces it, so a field missing from the schema is not merely undocumented: it cannot be sent at all. `tests/test_schema_closure.py` requires each write schema (entity types, timesheet, timer start, absence, comment, rate) to list exactly the fields of its request model, by wire or Python name (`SUBSET_BY_DESIGN` excuses timer start) (this is how `budget`/`timeBudget`/`budgetType` were unwritable before #27, and a customer's `color` and a timesheet's `exported` until the test existed). All entity `data` schemas are derived from their forms (`_form_data_schema`; customer, project and activity in `_customer_project_activity_data`, with `notes` for what a field name does not say and `override` for the budget block and the ISO patterns), and checked by the same test
7. **Never manufacture a write field.** Kimai builds every API form per token and per instance setting; a field on the wire that is not on the form fails the whole request with `This form should not contain extra fields.` The client drops only `None` (`model_dump(exclude_none=True)`), so a handler default such as `data.get("billable", True)` or a model default such as `= False` is sent on every request. Omitted means "Kimai default", nothing else. `tests/test_write_payloads.py` pins this from both ends: each write action it covers, driven with its minimal input, must produce a payload whose keys are a subset of the caller's keys, and no `*Form` model may have a non-`None` default. Add a case there when you add a write action. PR #29 (`billable=True`) and the punch-mode `begin` were the two instances that motivated it

   Fields Kimai 2.78 only puts on the API form conditionally (from `src/API/*Controller.php`, `src/Form/**`):

   | Form | Field(s) | Present only when |
   |---|---|---|
   | Timesheet create/update | `begin`, `end` | tracking mode allows API times (punch-in/out: token has `view_other_timesheet`) |
   | | `billable` | `edit_billable_own/other_timesheet` |
   | | `fixedRate`, `hourlyRate` | `edit_rate_own/other_timesheet` |
   | | `exported` | `edit_export_own/other_timesheet` |
   | | `user` | `create_other_timesheet` (create) / `edit_other_timesheet` (update, 2.68+; `edit` on the record before) |
   | | `break` | Settings > Timesheet > Break time |
   | Customer / Project / Activity | `budget` | `budget_*` permission on that entity |
   | | `timeBudget` | `time_*` permission |
   | | `budgetType` | `budget_*` **or** `time_*` (`$showBudget = $showMoney \|\| $showTime`) |
   | | `teams` | create only |
   | Activity | `project` | create, or the activity is not global |
   | Customer | `address` (legacy single line) | that customer already has a non-empty address, so never on create; use `addressLine1`-`3`, `postCode`, `city` |
   | User create | `roles` | `roles` permission |
   | User update | `email` (not on self with an API token, 2.78+); `roles`; `enabled` (not on self); `language`, `locale`, `timezone` (`preferences`); `supervisor`; `systemAccount`, `requiresPasswordReset` (`roles` since 2.68, `password` before) | respective permission |
   | User create/update | `avatar` | the instance sets `theme.avatar_url` (**off by default**) |
   | Rates, Teams, Tags, Comments | none | always the full form |

### Common API Patterns
- **Filtering**: Most list endpoints support begin/end date filters in ISO format
- **Pagination**: Use size/page parameters for large datasets
- **Meta Fields**: PATCH endpoints for single name/value pairs
- **Permissions**: Many operations require specific permissions (noted in API docs)

### Testing API Compliance
See "Checking API compliance" above: `scripts/audit_api_models.py` (offline, client and models vs. Kimai sources), `tests/test_read_coverage.py` and `tests/test_filter_coverage.py` (CI, tool output and filters), and `scripts/verify_against_kimai.py` (online, read-only against a real instance).
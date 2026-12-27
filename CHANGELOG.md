# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.20.5] - 2026-12-27

Compatibility with Kimai 2.71 to 2.78.

**Using `--auto-provision`? Update the `ApiTokenBundle` plugin to 1.0.1 before you update Kimai to 2.78.**

### Fixed

- **Automatic onboarding failed on Kimai 2.78.** Kimai now stores only a hash of each API token and removed
  the method `ApiTokenBundle` 1.0.0 used to return the new one. The request answered 500 after the new token
  was saved and the previous one deleted, so the user could not sign in and lost the working token. Bundle
  1.0.1 fixes it and runs on every Kimai from 2.65.0 on. With the old bundle on Kimai 2.78 the server now
  logs an error that says what to update, at startup and at each sign-in, and no longer asks Kimai for a token,
  so the user keeps the one they have.
- **Negative durations for `break` and `timeBudget` are refused with a clear message**, on every Kimai version.
  Kimai 2.75 and later answer them with a bare 400; a negative break or budget had no use before either.

### Changed

- The user schema and the hint for `This form should not contain extra fields.` say that Kimai 2.78 no longer
  accepts `email` for the token's own account, not even unchanged.

## [2.20.4] - 2026-12-18

### Changed

- **Listings leave out meta fields without a value.** `entity ... action=list` for customers, projects,
  activities and invoices printed every configured custom field of every record, mostly as `(empty)`; on an
  instance with many custom fields that was most of the output. A listing now shows only the fields that hold
  a value, and no `Meta Fields:` header when none does, as timesheet rows already did. `action=get` (and the
  record shown after create and update) still lists every field, empty ones as `(empty)`, so a caller can
  see which fields exist and can be set. Values are quoted as before.

### Fixed

- **`entity` create and update of a customer, project or activity failed whenever `data` carried `metaFields`.**
  Kimai answered every such request with HTTP 400 `This form should not contain extra fields.`, on create and
  update alike, so the whole write was lost, not only the meta fields. Kimai binds `metaFields` on these forms
  as a `MetaFieldsCollectionType`: a collection keyed by the field's name that accepts no new entries, so the
  `[{"name", "value"}]` list the tool sent was always "extra fields". `metaFields` keeps its list shape in the
  schema, but the client no longer puts it on the form: the entity is saved first, then each field is written
  with `PATCH /api/{customers,projects,activities}/{id}/meta` (one request per field, the endpoint the `meta`
  tool uses), on create with the new ID; an update that carries nothing but `metaFields` sends no entity PATCH
  at all. If a field is refused, the result is an error that says the entity
  was saved, names its ID, and lists each failed field with Kimai's reason; it is never reported as success.

## [2.20.3] - 2026-10-28

### Changed

- **The `entity` tool has one schema, for clients and server alike.** 2.20.2 showed clients a flattened copy
  and validated against another one with a root `allOf`. Now the schema has no combinator at its root, `data`
  offers one alternative per type and action, and the rule that ties `data` to the call's type and action is
  checked before the schema: a wrong key is still named against that type's fields (`at 'data': ... 'country'
  was unexpected`), `data` on an action that takes none is refused, and a write the API does not offer
  (holiday create and update, tag update, invoice create) is answered with its reason, also without `data`.
  A missing `id` on get, update or delete is now reported by the handler (`'id' parameter is required`)
  instead of the schema.

## [2.20.2] - 2026-10-28

### Fixed

- **The `entity` tool went missing in Claude clients** ([#38](https://github.com/glazperle/kimai_mcp/issues/38)).
  Its input schema had an `allOf` at the root, which the Anthropic API refuses there. Depending on the
  client, the tool was dropped (no way to create or update customers, projects, activities, users, teams
  or tags), the schema was flattened by the client and lost its per-type `data` fields, or the whole
  request failed. Clients now get a plain object: `data` offers one alternative per type and action
  (`type=customer, action=create|update: ...`), so every field stays documented. The server still
  validates each call against the full schema, so a customer field sent for a project is refused as
  before.

## [2.20.1] - 2026-10-24

### Security

- **Text a Kimai user writes could forge records in a listing.** Timesheet rows are one line each since
  2.20.0, but a line break in an alias, an account number, a preference, a project or tag name, a meta
  field or a comment started a line of its own, and one shaped like `#6 2026-09-01 11:00-12:00, 8.00 h,
  ... bob (#4)`, `User: admin (ID: 1)` or `Exported: No` read as another record or field. Inside a row an
  alias such as `Bob (#4) - approved by Ana (#5)` did the same without any line break. A plain user can
  edit their own profile and preferences, so this needed no special rights. Now:
  - every text field of a read model is joined to one line when it is parsed, except the few that may
    span lines (descriptions, comments, meta and preference values, the legacy customer address);
  - those are shown JSON-quoted wherever they would be ambiguous (a line break, an invisible character
    such as a zero-width space, a bidi override, a variation selector or a Hangul filler, outer
    whitespace, a first character that could be a quote, such as `"` or U+05F4 `״`), and joined with
    ` | ` in a one-line row. The quoting is lossless, so a value read with `get` can be written back;
  - a meta value or tag is quoted when it holds a separator (`CA-1, approved=yes`), and a name in a row
    when it holds `#` or ` / `. Beyond ASCII only letters, digits, numbers and currency signs, the
    modifier letters that are part of words, combining marks right after a letter, and typographic
    apostrophes and dashes stay unquoted, so look-alikes count too (fullwidth `，` `＝` `＃`, U+201A `‚`,
    U+266F `♯`), including those Unicode normalization does not fold; names in Japanese, Devanagari or
    with a decomposed umlaut stay as they are.
- The user list of `include_user_list` and `user_guide` shows each account's status before its alias:
  an alias `Ana (inactive)` made an active account read as a disabled one. A comment in `comment
  action=list` is labelled `Message:`; unlabelled, a one-line message `By: admin` read as its author.
- **A 401 is never lost, and a revoked token recovers.** The client flags every 401. A tool call that saw
  one, also where the tool reported the failure as text (a batch result, `config type=all`, a name
  lookup), marks its session; the streamable server replaces it on the next request, once, and the
  legacy `/mcp/{slug}` route does too. A provisioned user's token is forgotten at that moment, and at
  session start after a restart, and their OAuth tokens stop verifying, so the client is asked to sign in
  again, which provisions a new token (it used to get 503 until someone reconnected twice). The request
  whose session start Kimai refused gets that 401 itself. A 401 inside a success response (Kimai's error
  envelope) is flagged like any other.

### Fixed

- **An outage no longer shrinks an answer about everyone.** User discovery (`user_scope=all` for
  absences and `lock_month`/`unlock_month`, `include_user_list`, `user_guide`) skips a team the token
  may not open, but reports any other failure of `GET /teams` or a team's details (a timeout, a 5xx, a
  401) instead of answering from the other teams: `lock_month user_scope=all` locked one team, left the
  other open and reported success. `GET /users` is asked only when the teams name nobody.
- `absence list` and `statistics` for all users fail on an outage instead of answering "Found 0
  absence(s)", and name the users whose absences the token may not read. `absence attendance` lists those
  as not checked; it counted them present, and reports an outage as such instead of "you may need a
  permission". A Kimai without the absence endpoints (core Kimai has none; they come with the
  WorkContract plugin) gets an error naming the plugin instead of zero absences. After the first failure
  that is not a 403/404, the per-user requests not started yet are no longer sent. A begin date after the
  end date is refused with a message; the plugin answered it with a bare 404.
- Streamable server: a replaced session answers its user's running requests before it stops (it
  cancelled them, or dropped the answer of a call that had just finished); sessions are built under a
  lock per user, so one user's slow Kimai no longer holds up another's first request; after a failed
  session start the user's requests are answered at once for 10 seconds instead of each trying again
  (with retries, under that lock); two concurrent requests for a forgotten user no longer end in an
  HTTP 500; the legacy route builds a configured user's missing session on demand and keeps a
  provisioned session it is using (the idle sweep released it every hour).
- With `--provision-store`: a deployment whose users all come from the store starts during a Kimai outage
  instead of restarting until Kimai is back, and concurrent writes to the store no longer lose entries or
  leave a file that does not decode.
- `analyze_project_team` finds a project whose name holds a line break by the name as tools show it
  (`Support | 2023`) or as stored.
- Without Kimai's pagination headers (a proxy may drop them) a full page says "There may be more
  records" instead of promising a next page; with only `X-Total-Count`, the count decides.
- The "only your own records" probe asks for one plain row, not an Expanded one; the page request no
  longer modifies the caller's filter.
- A direct client caller's `size=0` is left to Kimai's default and a page below 1 is page 1.
- `filters.meta` states that a value with a colon needs Kimai 2.35+ (the README too).

### Internal

- `kimai_mcp/text.py` (`one_line`, `quoted`, `value_text`, `label_text`), `KimaiModel.multiline_fields`
  (applied by one model validator per class to the fields that can hold text; a 500-row Expanded page
  parses in about 40 ms instead of 20), `client.unauthorized`, `UserMCPSession.token_rejected`,
  `batch_utils.read_batch`.
- `tests/test_read_coverage.py::test_no_text_field_starts_a_line_of_its_own` puts a line break into
  every string of every read surface's payload in turn, so a render site that drops `quoted` fails CI.
- Invoice and timesheet `meta_fields` are `MetaField` models like those of customers, projects and
  activities.
- `scripts/audit_api_models.py`: `EXPECTED_SHAPES` is keyed by client method and route, so excusing
  `TimesheetExpanded` for `get_timesheet_page` no longer excuses it for `get_timesheets`.

## [2.20.0] - 2026-10-23

### Changed

- **`timesheet action=list` returns one page, with names.** Without `page` it used to fetch every page and
  ignore `size`; now it reads exactly the requested page (`page`, default 1; `size`, default 50, at most
  500), reports Kimai's total from the `X-Total-Count` / `X-Total-Pages` headers ("Found 57 timesheets,
  showing 1-50") and says which `page` comes next. A page past the end is a sentence, not an error. It asks
  Kimai for the Expanded rows (`full=true`), so each entry names its customer, project, activity and user
  instead of listing IDs. `calculate_stats` and `filters.meta` still read the whole filter, and show the
  requested page of the result.
- **Compact timesheet rows** in `timesheet action=list` and `timer action=active|recent|favorites`: one
  line with date, times, hours, break, `Customer / Project (#id) / Activity (#id)`, user and description,
  plus a line for `not billable` / `exported` / rates and one for tags and meta only when they apply. Fifty
  entries are about a third shorter than before (measured in characters), names included. The user is
  printed only where other users' records were asked for; `timer` actions never print it, since those
  endpoints return the token's own records only.
- **Shorter tool schemas.** All tool schemas together went from about 41,000 to 30,500 characters
  (roughly 10k to 7.6k tokens per request). The customer, project and activity `data` schemas are now
  derived from their forms like the other types, the budget explanation is stated once per field instead
  of at length, and descriptions that only repeated the field name are gone. Schema defaults that invited
  a client to send `visible: true` / `billable: true` are gone too. A test caps the total.

- Kimai's 4xx answers are logged as warnings instead of errors: they are answers to the request, which
  the tool reports, and the name lookups draw a 403 from `GET /users` routinely. 5xx answers and
  connection failures stay errors.

### Added

- **Retries for reads.** A GET that gets 429, 502 or 503, or whose established connection breaks (a
  reset, or a keep-alive connection the server had closed), is retried twice (0.5 s, 1.5 s; a
  `Retry-After` of up to 10 s wins). Not retried, because each would fail the same way again and cost up
  to the full timeout: a refused connection, an unknown host, a timeout, a 504 (the gateway gave up on a
  slow Kimai) and a `Retry-After` above 10 s. Writes are never retried: a POST or PATCH that timed out
  may have reached Kimai, and repeating it could create a record twice or toggle a flag back.
- **More notes when Kimai ignored a filter.** Records of a customer that was not requested are flagged like
  those of other projects and activities (Kimai drops unknown customer IDs and then does not filter by
  customer). An empty result for `user_scope=all`, or for users other than the caller alone, says that
  Kimai may have ignored the user filter: without `view_other_timesheet` it searches the caller's records
  only, and the caller may have none.
- With one page listed, the "every record returned is your own" note asks Kimai for one record of the
  same filter for the caller alone and compares the totals, instead of reading every page.

### Security

- **A failed write logged its request body.** When Kimai refused `entity type=user action=create` (for
  example "The username is already used."), the log line carried the whole payload, the new user's
  `plainPassword` and `plainApiToken` included; on the streamable server that log is shared by all users,
  and the stdio server also logged the tool arguments. The client now logs only the query string, and the
  server masks every password, token and secret value in the arguments it logs.

### Fixed

- A fetch that ended exactly at the record limit (10,000 for statistics and the meta filter, 5,000 for
  the analysis) was reported as cut off. The page loop now stops at Kimai's `X-Total-Pages`, which also
  saves the 404 probe after a full last page; a record Kimai repeats on a later page is counted once.
  When the limit does cut the result off, the listing says "Found at least N".
- A `Retry-After` given as an HTTP date (RFC 9110) was ignored and the request retried at once.
- `analyze_project_team` names the caller when the user list is not readable (it showed "User ID 1"
  where `timesheet list` showed the name), and an empty analysis for `all` or a specific user notes that
  Kimai may have searched the caller's records only.
- `analyze_project_team` with `project_id` asked `GET /projects/{id}` again for a project that had
  already answered 403; the client now remembers each refused project.
- Records whose customer cannot be told (their project is not in the readable project list, or that
  list failed) are counted in a note instead of silently escaping the customer check.
- A free search term like `name:~` or `name:""` makes Kimai count a record once per meta field it has
  (Kimai 2.70.2, `SearchHelper` without DISTINCT); the listing says so instead of reporting the
  inflated total.
- The empty-result notes name both reasons Kimai ignores a user filter (no `view_other_timesheet`, or a
  user ID that does not exist), and `user_scope=all` no longer fetches the current user for it.

### Internal

- The name lookups ask for the activities of the shown rows' projects only (Kimai adds the global ones)
  instead of every activity, and the client remembers a 403 from `GET /users` (view_user is role-wide).
- `client.get_timesheets` always reads every page and returns `(records, fetched_all)`; one page with
  Kimai's totals is `get_timesheet_page`. The heuristic that decided by itself whether to page through
  everything is gone, and so is the handler's second page loop. `get_users` takes a `UserFilter`. Shared
  helpers: `tools/lookups.py` (`best_effort`, `record_names`, which looks up only what is printed) and
  `tools/search_term.py` (what Kimai's search term takes literally; a colon in a meta value is literal
  since Kimai 2.35, which splits `name:value` at the first colon).
- `scripts/audit_api_models.py` follows `_request_with_headers` and knows that `GET /timesheets?full=true`
  returns `TimesheetExpanded` (`EXPECTED_SHAPES`); `scripts/verify_against_kimai.py` checks the pagination
  headers and the Expanded listing on a live instance. `tests/test_read_coverage.py` maps the
  `TimesheetPage` container to its rows, so a getter returning it cannot escape the surface check.

## [2.19.0] - 2026-10-23

### Added

- **Timesheet meta fields are readable.** `timesheet action=list` and `action=get` now print the
  non-empty meta fields of each entry (`Meta: issue_tracker_id=CA-376`). They could be written with
  `meta_update` but never read back, although Kimai has always sent them: `metaFields` is in the
  `Timesheet` serializer group, which `GET /timesheets` uses with and without `full=true` and
  `GET /timesheets/{id}` uses too, so this costs no extra request. Kimai serializes the stored, visible
  meta rows; a stored row without a value arrives as `null` and is skipped.
- **`filters.meta` on `timesheet action=list`**, e.g. `{name: "issue_tracker_id", value: "CA-376"}`.
  It is sent as Kimai's `name:value` search term as a pre-filter, and then matched exactly
  (case-insensitive, names too) on the MCP side, because Kimai compares that term with
  `LIKE '%value%'` and `CA-376` would otherwise also return `CA-3760`. The whole result is fetched (in
  pages of 500) before matching and the requested page is cut out afterwards; paging the pre-filter
  would hide exact matches behind near-misses. Without `value` it matches entries where the field is
  set; `value: ""` matches entries where it is not, including entries saved before the field existed
  (no server term: Kimai's `name:""` misses values cleared to `''`). A value with spaces, a leading `!`
  or a backslash falls back to `name:*` plus the exact match. An entry whose row is not sent back (saved
  before the field existed, or while it was hidden) cannot be checked here: it counts for an empty
  search, is kept as Kimai's match when Kimai searched this value, and is left out when it could not;
  each case is stated in a note. The plain `filters.term` still searches the description only.
- **Filters Kimai offers but no tool could send.** `timesheet action=list`: `users`, `customers`,
  `projects`, `activities` (several IDs), `tags`, `order_by`, `order`, `modified_after` (UTC).
  `entity action=list`: `ignore_dates`, `global_activities`, `customers` and `begin`/`end` for projects,
  `projects` for activities, `order_by`/`order` for users, `name` for tags, `group` for holidays.
  `analyze_project_team` takes `project_id` as an alternative to `project_name`.
- **Checks for the whole bug class behind the timesheet meta fields**, so the next instance fails CI
  instead of waiting for a user to notice. `tests/test_read_coverage.py` changes every field of every
  record a tool renders, one at a time, and fails when the output does not change; it also requires
  that whatever a tool can write is readable again. `tests/test_filter_coverage.py` does the same for
  filters, tool argument to client call. `scripts/audit_api_models.py` now also reads Kimai's
  controllers and the client source: wrong response model per route, query parameters the client
  cannot send, fixed-value parameters typed with a different value set, deprecated and unused routes.
  It resolves traits and virtual properties, which it used to skip, and exits 2 instead of 0 when a
  source could not be read. `tests/test_doc_examples.py` validates every documented tool call in the
  README and `examples/` against the schemas.
- **`entity type=invoice action=update`** sets status, payment date and comment (Kimai 2.68+,
  permission `edit_invoice`, `PATCH /api/invoices/{id}`).

### Changed

- **Every tool input object is closed** (`additionalProperties: false`), set centrally in the tool
  registry so it covers every tool. A misspelt key (`filters.projet`, `data.emial`) is now an input
  validation error naming it; before, it was ignored while the call reported success. User, team, tag
  and invoice writes got closed `data` schemas derived from their request models.
  `tests/test_schema_closure.py` checks that every key a handler reads is declared and that each write
  schema lists exactly its model's fields.
- **`timer action=recent`** reads Kimai's recent activities (`/timesheets/recent`): the latest record of
  each customer/project/activity combination, with names, ready for `timer action=restart`. It used to
  repeat `timesheet action=list` with IDs. `size` is capped at 100, as Kimai 2.67+ does.
- **Tracked against Kimai 2.70.2** (was 2.66.0). Kimai 2.68 serializes an invoice's `paymentDate` as a
  date; both forms parse. The conditional form fields changed for the timesheet `user` and the user
  flags `systemAccount` / `requiresPasswordReset`; see CLAUDE.md.
- Argument validation builds the schema validator once per tool instead of on every call
  (`jsonschema.validate()` re-checked the schema each time, about 70 ms for the entity tool).

### Fixed

Each of these was data Kimai sent (or a filter it offered) that a tool silently dropped:

- **`user_current` showed no roles, supervisor, teams or preferences**: `/users/me` was parsed as
  `User`, which has none of them. It is a `UserEntity` now, and `UserEntity` is a subclass of `User`.
- **`entity type=user`** printed name, title, status and colour only. `get` now shows email, account
  number, language, locale, timezone, avatar, system account, roles, supervisor, teams (with the
  team-lead flag) and the preferences, so a work contract written with `set_preferences` can be read back.
- **`entity type=team action=get`** now lists the customers, projects and activities the team has
  access to (what `team_access grant/revoke` changes), and member IDs, which `remove_member` needs.
- **Invoices** show currency, VAT rate, creator, file name and meta fields (writable with the `meta`
  tool since v2.12, never readable); the listing shows the same as `get`.
- **Timesheet rows** in `timesheet list`, `timer recent`, `timer active` and `timer favorites` show
  billable, exported, break and the rates Kimai sent; the timer rows also show the user and meta fields,
  `timer recent` the tags and end time.
- **Activities** show their colour and say when they are global; **holidays** their group and half-day
  flag; a **customer** with both the structured and the legacy single-line address shows both.
- **Finished and not yet started projects could not be listed.** Kimai's project listing returns only
  projects running today unless the request names a day; `filters.ignore_dates=true` now lists them
  all, and `begin`/`end` list the projects running at any time in that period (matched against each
  project's start and end, since Kimai's own `start`/`end` are ANDed day checks).
- **`order_by` advertised sort fields Kimai's API rejects.** Projects listed eleven, the API takes
  `id`, `name`, `customer`; anything else was a 400. The allowed values per type now come from the
  filter models, which the audit checks against Kimai.
- **`entity action=list` ignored filters silently** when they do not apply to the type (e.g.
  `customer` for activities). The result now ends with a note naming them.
- **Lookups missed finished projects, hidden activities and disabled users**, for the same reason:
  `analyze_project_team` answered "No project found" for a finished project, and it and the
  timesheet statistics showed those records as bare IDs. An exact project name now wins over partial
  matches and a visible project over a hidden one of the same name; names with `:` or a leading `!`
  (search syntax for Kimai: `:`, a word starting with `!`, a backslash) are matched without a server
  term. `analyze_project_team` with `user_scope=team` lets Kimai filter by the team's users, falling back
  to everyone's records (with a warning in the report) when Kimai refuses a member (403), and keeps the
  team's records in either case.
- **`analyze_project_team` failed for every token except a super admin's**: it lists users only to
  print their names, and `GET /users` needs `view_user`. A refused name lookup now degrades to team
  member names or user IDs, with a note. `project_id` works for tokens that may not open a single
  project (the listing is searched instead). The analysis fetches in pages of 500 (was 50, 100 requests
  for 5000 records). With `user_scope=specific`, records of anyone else than the requested user (what
  Kimai returns when it ignores the filter) are refused instead of being reported as that user's; a
  team or `all` analysis made of the caller's records only says so.

Other fixes:

- **`timesheet action=batch_export` un-exported records that were exported already.** Kimai's export
  endpoint toggles the flag; records are now read first and only toggled when not exported yet, and a
  repeated ID is processed once.
- **`analyze_project_team` analysed a silently truncated dataset** for projects with more than 5000
  records in the period: the client stopped at 100 pages and the size guard compared against 10000. The
  analysis now refuses a truncated fetch and asks for a shorter period.
- **Filters Kimai ignored were not reported.** Without `view_other_timesheet`, or for user IDs that do not
  exist, Kimai returns the caller's own records for `user`/`users`, and it answers `user_scope=all` with
  the records the token may see (without `view_all_data`: its own and those of teams it leads). Unknown project and
  activity IDs make it drop that filter entirely. When the returned records show this (records of users,
  projects or activities that were not requested, or only the caller's records for `all`), the listing
  now says so instead of presenting them as the requested ones. Unknown customer IDs, and cases where
  the caller has no records in the period, cannot be told from the records and are not reported.
- **A date-only `end` dropped the whole last day** in `timesheet action=list` and
  `analyze_project_team`: Kimai keeps records started at or before `end`, and `2025-06-30` meant
  midnight. A date alone now means the end of that day, as does the same midnight given as begin and end
  (the listing used the next midnight, which took that day's first records too).
- `page` and `size` must be at least 1; a negative value used to be sliced from the end of the result.
- An integer argument given as `1.0` (JSON Schema's "integer" accepts it) is passed on as `1`; it used
  to reach Kimai as `/timesheets/1.0` (404) or `size=10.0` (400).
- **A repeated ID in a batch action** ran twice: deletes reported a false failure, exports undid
  themselves. Every batch action processes an ID once.
- **`entity type=user action=update` needed email, language, locale and timezone on every call**, and
  the last three are only on Kimai's form with the `preferences` permission, so a token without it
  could not change a user's title at all. A team rename needed the whole member list. Both take
  just the changed fields now.
- **A customer's `color` and a timesheet's `exported` could not be written**: the closed schemas did
  not list them although the request models had them.
- **An invalid value** (a sort field Kimai does not accept, an ambiguous duration) is reported as
  "invalid value for 'order_by': ..." instead of pydantic's full report with type codes and links.
- Meta fields and preferences without a value (null or `''`) print "(empty)" instead of "None" or
  nothing, in `set_preferences` too; tag listings refuse
  `name` and a different `term` together instead of dropping `term`; `stats_format=json` lists only the
  reported projects' names, not every project of the instance.
- Batch results said "Exportd" and "Rejectd".

## [2.18.2] - 2026-10-02

### Fixed

- **`calculate_stats` no longer reports a made-up overtime figure** ([#30](https://github.com/glazperle/kimai_mcp/issues/30)).
  `expected_hours` was `days with entries x 8h` and `overtime_hours` was clamped at zero, ignoring the
  work contract, public holidays, absences, carryovers, manual bookings and negative balances. Both keys
  are removed from `stats_format=json` and the report lines are gone; every format now carries
  `working_time_balance: null` and a `working_time_note` pointing to Kimai's Working times page
  (Employment contract > Working times), the only place Kimai currently exposes the real balance.
- An omitted `stats_format` now really defaults to `summary`, as the schema states. It used to append
  the full timesheet listing after the report.
- **Listings no longer fail when the result count is an exact multiple of the page size.** Kimai
  answers the page after a full last page with 404; that is now treated as the end of the data.
- **`size` above 500 is no longer reported as complete.** Kimai caps the page at 500, and a capped
  page used to count as the last one, so statistics silently covered only 500 records.
- **Statistics with an explicit `page` cover the whole filter** instead of starting at that page;
  the listing after the report still shows only the requested page.
- **Hours use Kimai's `duration`** (end - begin - break, after rounding) in the statistics and in the
  `Duration` lines of listings, `get`, `timer stop` and `timer recent`, matching Kimai's own totals.
- **Several users at once are counted in person-days**, so "Average Hours/Day" no longer divides
  everyone's hours by the number of calendar days. In `stats_format=json` the existing
  `working_days_count` / `avg_hours_per_day` keep their meaning (calendar days); the new
  `person_days_count`, `avg_hours_per_person_day` and `user_count` carry the per-person figures.
- **Year-over-year comparison skips years the range only partly covers** (marked `partial`), instead
  of reporting e.g. "+50%" for an unchanged workload.
- **Absence statistics** count a half day as 0.5 instead of 1 and no longer convert durations with a
  fixed 8-hour day. An entry with an explicit duration is counted in hours only (new `total_hours`
  and per-type `hours`), not additionally as a day.
- **`begin` / `end` with an offset or `Z`** on `timesheet action=list`, `timer action=recent` and
  `analyze_project_team` are rejected with a clear message. Kimai only accepts local time on
  `/timesheets` and used to answer with a bare 400.

## [2.18.1] - 2026-09-09

### Fixed

- **Omitted timesheet options are no longer manufactured on create.** The handler used to send
  `billable=true` and an empty `tags` value even when the caller omitted both. Kimai removes the
  `billable` form field when the token lacks `edit_billable_own_timesheet` (or its other-user
  equivalent), so an ordinary create could fail with `This form should not contain extra fields.`
  Explicit values remain supported. Note for privileged tokens: an omitted `billable` used to be
  forced to `true`; it now follows Kimai's automatic default (the billable flag of the activity,
  project or customer), the same as a record created in the UI.
- **No more client-side `begin` on timesheet create and timer start.** Both used to send
  `datetime.now()` when the caller omitted `begin`. In punch-in/out tracking mode Kimai has no
  `begin` / `end` field on the API form unless the token holds `view_other_timesheet`, so every
  create and every timer start by a plain user failed with the same extra-fields 400 as above.
  Kimai uses the current timestamp itself when `begin` is absent. A `begin` passed explicitly to
  `timesheet action=create` is still sent (the `timer` tool never accepted one). Such a token still
  cannot post a *completed* entry, because that needs `end`, which the same flag gates; it can only
  start a timer and stop it later.
- **`rate action=add` requires `rate`.** A missing value used to be sent as `0`, silently booking a
  zero rate; it is now a tool error. `isFixed` and the absence `halfDay` are only sent when given.
- **Guard against the whole bug class.** `tests/test_write_payloads.py` drives every write action
  with its minimal input and fails if the payload contains a key the caller did not supply, and
  checks that no request model carries a non-`None` default (`AbsenceForm.type` lost its `"other"`
  default; the tool always required it). Documented as guideline 7 in `CLAUDE.md`, with the list
  of fields Kimai 2.66 gates per permission or setting.
- **An invalid update is no longer reported as a pydantic crash.** Kimai answers an invalid PATCH on
  a timesheet, user or team with **HTTP 200** carrying the form-error envelope instead of a 4xx
  (customers and activities were moved to 400 in 2.66). The client parsed that envelope as the
  entity and surfaced `3 validation errors for TimesheetEntity`, so the API message and every hint
  in `format_api_error()` were lost on exactly the path that needs them. Such a body is now turned
  back into a `KimaiAPIError` with its real status code and details.
- **Customer writes match Kimai's form again.** The closed customer schema exposed `address`, which
  Kimai only offers when that customer already has a legacy address (never on create), and hid
  `addressLine1`-`3`, `postCode`, `city` and `buyerReference`, which are unconditional and were
  therefore unsendable. All five are now writable and `address` documents its own trap.
- The extra-fields hint additionally names `avatar` (needs `theme.avatar_url`, off by default) and
  the customer `address` case; the conditional-field table in `CLAUDE.md` corrects `budgetType`,
  which Kimai adds for the `budget_*` **or** the `time_*` permission, not only the former.

## [2.18.0] - 2026-09-05

Tracks **Kimai 2.66.0** (released 2026-09-05). Nothing in 2.17.x crashes against 2.66, but a
plain-user token now gets timesheets without rate fields, listings carry the budget, projects have
a lock date, and two new endpoint groups exist.

### Added

- **Project `lockedUntil`** (Kimai 2.66+, kimai/kimai#6103). Timesheets beginning on or before this
  calendar day cannot be created, edited, stopped, restarted, duplicated or deleted in that project,
  admins included. Read model, edit form, `entity` project `data` schema (the schema is
  `additionalProperties: false`, so without the entry the field could not be sent) and
  `serialize_project` (`Locked Until:` line). Bound by Kimai with the same `date_format` option as
  `start`/`end`, so the same per-action split applies: `YYYY-MM-DD` on create,
  `YYYY-MM-DDTHH:MM:SS` on update, `""` clears. New orderBy `project_locked_until` documented.
- **Error hints for the lock date.** A 400 containing `The project is locked until ...` and a 403 on
  a timesheet write now explain the lock and how to move the begin or set `lockedUntil` earlier.
  `KimaiAPIError` carries `method` and `endpoint` of the failed request so hints can be scoped to
  the endpoint family instead of decorating every 403.
- **Hint for routes the instance does not have.** Symfony's `No route found` 404/405 now says the
  endpoint needs a newer Kimai (invoice delete and favorites: 2.66+; comments 2.57+; invoice meta 2.56+).
- **`timer` actions `favorites`, `favorite`, `unfavorite`** (Kimai 2.66+, kimai/kimai#6143):
  `GET/POST/DELETE /api/favorites/timesheets[/{id}]`. Favorites are the user's own records used as
  templates for `restart`; need `start_own_timesheet`. Client methods `get_favorite_timesheets`,
  `add_favorite_timesheet`, `remove_favorite_timesheet`.
- **`entity type=invoice action=delete`** (Kimai 2.66+, kimai/kimai#6141): `DELETE /api/invoices/{id}`
  with the `delete_invoice` permission, also in `batch_delete`. Was a hard "not supported" error.
  Invoice create/update remain unavailable through the API.
- **`scripts/verify_against_kimai.py`** probes `/timesheets` (rate-field presence, parsed as `None`
  when stripped), `/projects` (`lockedUntil` on every row), and `/favorites/timesheets` (read-only)
  on 2.66+, and version-gates the "budget stays out of listings" assertion that 2.66 invalidated.
  `scripts/audit_api_models.py` defaults to `2.66.0`.

### Changed

- **Timesheet rate fields are optional per record** (Kimai 2.66+, kimai/kimai#6139,
  `RateExclusionStrategy`): `rate` and `internalRate` (and on entity responses `fixedRate`,
  `hourlyRate`) are omitted for records the token may not see the rates of
  (`view_rate_own_timesheet` / `view_rate_other_timesheet`; the default `ROLE_USER` has neither).
  `TimesheetEntity.rate` now defaults to `None` instead of `0.0`, so a stripped rate is no longer
  reported as a zero rate; `timesheet action=get` prints
  `Rates: not visible to this token (...)` when all four are absent.
- **Budget fields appear in listings** (Kimai 2.66+, kimai/kimai#6140, `BudgetExclusionStrategy`):
  `budget`/`timeBudget`/`budgetType` moved to the groups `Budget_Money`/`Budget_Time` and are now
  part of `GET /api/customers|projects|activities` for records the token holds the `budget` resp.
  `time` permission for. The models already accepted them; listings rendered by `entity ... list`
  therefore now include the budget lines. Stale "entity only" comments and schema texts corrected.

### Not implemented (Kimai marks them `x-internal`)

`POST /api/projects/{id}/duplicate`, `POST/DELETE /api/dashboard/widgets[/{widget}]`,
`DELETE /api/users/roles/{id}`, `DELETE /api/invoices/documents/{id}`,
`DELETE /api/invoices/templates/{id}`. Kimai may change internal routes without notice.

## [2.17.2] - 2026-09-03

### Added

- **Typed `data` schema for `entity type=activity`.** Activities were the only entity type without
  one, so their write fields were undocumented for the caller and a typo in a field name became an
  empty PATCH reported as `Updated` (the `ActivityEditForm` ignores extras). The branch mirrors
  Kimai's `ActivityEditForm` (2.65.0): `name`, `number`, `comment`, `invoiceText`, `project`,
  `teams`, `color`, `visible`, `billable`, the budget block and `metaFields`, with
  `additionalProperties: false` like the customer and project branches.
- **`scripts/audit_api_models.py` pins the duration grammar.** `models._DURATION_ALTERNATIVES` is
  a hand transcription of the `$patterns` array in Kimai's `src/Validator/Constraints/Duration.php`
  and is used to reject input locally, so a widened upstream grammar would make the client refuse a
  duration Kimai accepts. The audit now compares the two verbatim and fails on a difference.

### Fixed

- **`teams` on the customer, project and activity edit forms is a list of team ids**, not a single
  int: Kimai's `TeamType` is bound with `multiple => true`. The field is now also in all three
  `data` schemas (it was in none, so it could not be sent at all). Kimai binds it on create only;
  the extra-fields hint names it for `action=update` and points to `team_access`.
- **`entity type=activity action=update` no longer requires `name`.** `ActivityEditForm.name` was
  a required `str`, unlike the customer and project forms, so an update that only touched another
  field (`data={"timeBudget": 7200}`) passed the schema and died in Pydantic with `Field required`.

### Changed

- The budget and `metaFields` blocks of the three entity schemas come from small factory
  functions instead of three hand-synced copies; the three `time_budget` field comments were
  reduced to a pointer to `_normalize_duration`; the `timeBudget` note was dropped from the generic
  `data` description because every entity with `timeBudget` now has a typed branch carrying it;
  the tests share one `entity_data_schema()` helper (`tests/schema_helpers.py`).

## [2.17.1] - 2026-09-03

### Fixed

- **`timeBudget` round-trip overshot by a factor of 3600, and the budget fields were unwritable on
  customers and projects** (#27, #28). Kimai serializes `timeBudget` as an integer number of
  *seconds*, but binds it on write to `DurationType`, where a bare number is read as *decimal hours*
  (`Duration::parseDurationString()` routes anything numeric to `parseDecimalFormat()`, which
  multiplies by 3600). Writing back the `7200` that `action=get` reported would have set a budget of
  7200 hours; sending JSON `7200` instead of `"7200"` makes no difference because Symfony's
  `Form::submit()` casts every scalar to a string first.
  - The three `*EditForm.time_budget` fields now take `int | str`: an **int is seconds**, matching
    the read models, and is rendered as an unambiguous `H:MM:SS` colon duration on the wire; a
    **str keeps Kimai's duration format** unchanged (`"2"`, `"2.0"`, `"2h"` and `"2:00"` all mean
    two hours) and is validated locally against Kimai's `Duration` constraint so a malformed value
    says what is wrong instead of drawing a bare 400.
  - `budget`, `timeBudget` and `budgetType` were missing from the customer and project `data`
    schemas, which are `additionalProperties: false`, so `validate_arguments` rejected them before
    the handler ran. Only activities got as far as the Pydantic error the issue describes. All three
    fields are in both schemas now, with the unit split spelled out in the descriptions.
  - The `entity` output prints the time budget in hours *and* seconds
    (`Time Budget: 2.00 hours (7200 seconds)`), since the seconds are what an update takes back.
  - Thanks to @andrewmitchell-automations for the report, the analysis and the fix.
  - Follow-ups from the pre-release review: a bare-digit *string* (`"7200"`) is now rejected as
    ambiguous rather than forwarded, because Kimai would read it as 7200 hours and it is exactly
    what a caller produces by copying the seconds from a `get` and sending them as a string. `""`
    passes through and clears the budget, as it does in Kimai, and surrounding whitespace is
    stripped instead of rejected.
- **`break` on timesheets had the same 3600x problem.** Kimai binds `break` to the same
  `DurationType` (`src/Form/TimesheetEditForm.php`), so the integer seconds this server sent were
  parsed as decimal hours: a 15-minute break sent as `900` was stored as 900 hours and reported as
  success. `TimesheetEditForm.break_duration` now runs through the same normalizer (int = seconds,
  rendered as `H:MM:SS`; duration strings with a unit pass through; bare-digit strings are
  rejected), and the `timesheet` schema documents the unit.
- **`This form should not contain extra fields.` now also explains the budget permission gate.**
  Kimai only adds `budget` / `timeBudget` / `budgetType` to the API form when the token holds the
  `budget` resp. `time` permission for the entity; the hint used to blame `break` and a settings
  toggle, neither of which applies in that case.
- **`budgetType` description corrected.** Omitting the field on update leaves the stored type
  unchanged (Kimai's PATCH keeps missing fields) rather than reverting to a lifetime budget;
  reverting `month` is not possible through the tool and is listed as a limitation.

- **`ApiTokenBundle`: a failed token replacement could leave a user with no token at all.**
  `replaceExisting=true` deleted the user's existing tokens of that name and then created the new
  one, with a flush in between and no transaction around the pair. Anything failing in that window
  (a dropped database connection, a PHP fatal, a request timeout) destroyed the old token without
  writing the new one, and the user could not recover on their own because minting a token is an
  admin-permission operation.
  - The new token is now created *first* and the superseded ones deleted afterwards, both inside a
    single `wrapInTransaction`. The two guards are deliberately redundant: the transaction makes the
    pair atomic, and the ordering is what still holds if the transaction cannot be honoured, since
    every partial outcome then leaves a working token behind rather than none.
  - The tokens to delete are collected *before* the new one is created. Kimai's only unique
    constraint is on the token value, not on `(user, name)`, so "same name" cannot distinguish the
    old tokens from the new one and the deletion loop would otherwise remove what it just created.
  - Only the plugin changed; the Python package is unaffected and needs no release.

## [2.17.0] - 2026-08-14

Adds automatic Kimai onboarding for OIDC logins, and fixes `timer action=active`, which failed on
every response since the tool existed. The onboarding feature went through a hardening pass before
release; the `### Security` section below is the result and is worth reading before enabling it.

### Added

- **Automatic Kimai onboarding for OIDC logins** (`--auto-provision`, `provisioning.py`). Until now
  every user had to exist in `users.json` before they could sign in, together with an API token an
  administrator first clicked together in Kimai's web UI — two manual steps before a new colleague
  can use the connector at all. With the flag set, an OIDC identity that matches no configured user
  is resolved against Kimai's own user list and Kimai mints that user's personal API token on the
  spot, so signing in with the identity provider is the only step a user ever performs.
  - Matching runs six rules from strongest to weakest and stops at the first that matches. **Every
    rule must produce exactly one candidate**; a rule that hits several users aborts with
    "ambiguous" instead of guessing, because a wrong match would hand one employee another
    employee's token. The minted token is checked against `/api/users/me` and discarded if it
    resolves to a different user — but that guards a wrong *token*, not a wrong *match*, which is
    why the two name-based heuristics only run with `--provision-match fuzzy`. The default,
    `normalized`, compares emails, usernames and address local parts with umlaut/diacritic folding
    (`anna.vondorf` == `Anna von Dorf`); `exact` restricts it to full equality. The folded
    comparison requires an address of at least two name parts, because a single given name is not
    an identifier: `max@corp.example` must not be matched to a colleague whose Kimai alias is
    `Max` or whose address is `max@partner.example`. Those produce exactly one candidate, so the
    ambiguity guard cannot catch them — the rule itself has to refuse.
  - **Off by default and strictly additive.** Every failure mode — no match, ambiguous match,
    plugin missing, admin token without permission, Kimai unreachable — answers with the same
    generic "not authorized" page the OIDC callback already returned, with the reason server-side
    in the log only. Enabling it cannot change behaviour for a deployment that works today.
  - Provisioned users live in memory, like the OAuth access and refresh tokens; `--provision-store
    FILE` keeps them across restarts (plaintext tokens, written `0600`). Re-provisioning is
    idempotent — tokens are replaced by name — so a restart without the store costs one Kimai call
    at the next sign-in and leaves no dead tokens in the user's profile. A hand-written
    `users.json` entry always wins over a stored one.
  - Configuration mirrors the `--oidc-*` family: `--provision-kimai-url`, `--provision-admin-token`,
    `--provision-token-name`, `--provision-match`, `--provision-store`, `--provision-ssl-verify`,
    each with a `KIMAI_MCP_PROVISION_*` environment variable. A half-configured feature aborts at
    startup instead of silently rejecting every first sign-in.
- **`kimai-plugin/ApiTokenBundle`** — a small Kimai plugin supplying the endpoint Kimai lacks:
  `POST /api/users/{id}/api-token` (plus `GET` for metadata). Core Kimai can only *delete* tokens
  through the API; creating one is a web-form action, so the alternative would have been driving an
  admin web session through that HTML form. The plugin reuses Kimai's own `api-token` voter, i.e.
  it grants nothing the Kimai UI would not — the calling token needs `api-token_other_profile`
  (ROLE_SUPER_ADMIN by default). Requires Kimai 2.65+, is part of neither the Python package nor
  the Docker image, and has no automated tests: this repository's CI has no PHP toolchain.
- `KimaiClient.create_api_token()` / `get_api_tokens()` and the `AccessTokenInfo` /
  `AccessTokenCreated` models — the client side of that plugin.
- `UsersConfig.load(allow_empty=True)` and `UsersConfig.add_user()`. Without the first, a
  provisioning-only deployment could not boot at all: both loaders and `initialize_users()`
  insisted on at least one user existing before anybody had signed in.
- **`--provision-allowed-domains`** (`KIMAI_MCP_PROVISION_ALLOWED_DOMAINS`), a comma-separated list
  of mail domains that may be onboarded. See the security note below for why it matters.

### Security

A review of the auto-provisioning feature above, before its first release, found the following.
None of it can affect a deployment that leaves `--auto-provision` off, and all of it is fixed here.
`tests/test_provisioning_hardening.py` carries a regression test for each.

- **An outside account could be provisioned as one of your employees.** Every matching rule except
  the two `exact` ones compares the address *local part* against Kimai usernames and aliases, so it
  is blind to the domain the identity came from. With an issuer that can assert more than one
  (Entra's `common`/`organizations` endpoints, B2B guests, Google without an `hd` claim, social
  connections), `anna.vondorf@somewhere-else.example` matched the Kimai user `anna.vondorf` as the
  *single* candidate, so the ambiguity guard never fired and that employee's personal API token was
  handed over. The new `--provision-allowed-domains` bounds it; unset keeps the previous behaviour
  and now warns at startup that it is only safe for a single-tenant issuer.
- **The fuzzy `display-name` rule could be aimed at a colleague.** It matches on `name` /
  `given_name` / `family_name`, which are IdP-side profile fields a user can usually edit, and a
  missing `family_name` collapses the comparison to a bare given name. Setting a display name to a
  colleague's Kimai alias (aliases appear in every exported timesheet) produced exactly one
  candidate and minted that colleague's token. It now carries the same "at least two name parts"
  guard as the `normalized` rule.
- **The provisioned-user store could be committed.** `.gitignore` covered only `config/users.json`,
  so `config/provisioned_users.json` and `config/oauth_clients.json` were untracked but not
  ignored. Both hold plaintext secrets, and `docker-compose.yml` mounts `./config` into the
  container, so they appear inside a clone's working tree during normal operation: one
  `git add -A` published every user's Kimai token. `config/` is ignored now, with the examples
  re-admitted by name so a secret file added later is excluded by default rather than by somebody
  remembering to update this list.
- **Tokens were written before the file was locked down.** The store created its temp file at the
  process umask (typically `0644`), wrote and `fsync`ed the plaintext tokens into it, and applied
  `chmod(0600)` only afterwards, so any other uid could read it during a window the `fsync`
  deliberately widened; a `SIGKILL` in between stranded a world-readable `.tmp` full of tokens.
  Writes now go through `user_config.atomic_write_json()`, which creates at `0600` via `os.open`,
  `fsync`s both the file and its directory, and clears a stale temp file. `oauth.py` uses it too:
  it persisted `client_secret` values with neither `fsync` nor `0600`.
- The admin token's `view_user` permission, which `GET /api/users` requires, was never probed. A
  token holding `api-token_other_profile` but not `view_user` logged a reassuring line at startup
  and then failed every single sign-in. Both are checked now, and README documents both.

### Fixed

- **Auto-provisioning robustness**, from the same pre-release review as the section above.
  - A short given name silently disabled the `normalized` rule: the "at least two name parts"
    guard counted parts *after* the four-character floor had already dropped them, so
    `max.mustermann@` reduced to one part and fell through to a 403, although the folded forms
    match. Hit every short given name (max., tim., jan., eva., uwe., ben., leo.).
  - A persisted store could never recover from a token Kimai stopped accepting. `provision()`
    short-circuits on a stored entry before contacting Kimai, and the OIDC callback only calls it
    when nothing matches, so a revoked token (an admin deleted it, or a second replica re-minted it
    under the same name) survived every restart and every fresh sign-in, answering 503 forever.
    A 401 from Kimai now drops the session, and for a provisioned user its configuration and store
    entry too, so the next sign-in provisions again. Declared users keep their configuration and
    only lose the cached session.
  - Provisioned sessions grew without bound. Each directory member who signed in once cost a
    `KimaiClient` connection pool, an MCP server, a session manager and a task, and nothing ever
    released them. Idle ones are dropped after an hour and rebuilt on the next request.
  - A store that was valid JSON of the wrong shape (`[]`, `null`, a string value) raised
    `AttributeError` from `load_into()`, which runs synchronously in the server's `__init__` and so
    stopped the whole multi-user server, taking every hand-configured user with it.
  - `ProvisioningConfig.ssl_verify` copied `UserConfig`'s type but not its validator, so the
    documented `false` stayed the *string* `"false"`, which httpx reads as a CA bundle path and
    rejects in its own constructor during startup. The coercion is shared now.
  - `check_prerequisites()` constructed its client outside its own `try`, so it could raise despite
    documenting that it never does; in the lifespan that is "Application startup failed" rather
    than a logged warning. Same pattern in `provision()`.
  - The startup fail-fast keyed on whether provisioning was enabled rather than on whether anyone
    was declared, so 50 users in `users.json` plus an unreachable Kimai started anyway and served
    `/health` 200 with `user_count: 0` - no restart, no alert.
  - One process-wide lock spanned every network round trip of a provisioning run, although its
    stated purpose is only to stop one identity minting two tokens. Thirty first-time sign-ins
    serialized strictly, outliving the five-minute TTL of the OIDC login state. It is per identity
    now.
  - `normalize()` transliterated before NFKD and never composed, so decomposed input (macOS, some
    AD/LDAP exports) folded `Müller` to `muller` while the composed spelling folded to `mueller` -
    a silent 403 depending on how the directory stored the name.
  - `oauth.py` used `del` on a `_pending` entry that `cleanup_expired()` can remove concurrently,
    which became reachable once provisioning inserted a lock and three Kimai round trips before it:
    a bare 500 after the token had already been minted.
  - `docker-compose.yml`'s "uncomment to enable" block omitted the OIDC variables provisioning
    requires, so following it literally produced a container that exits 1 on every start - with
    `restart: unless-stopped`, a boot loop whose only symptom is one log line.

- **`timer action=active` failed on every response** ([#24](https://github.com/glazperle/kimai_mcp/issues/24),
  [#25](https://github.com/glazperle/kimai_mcp/pull/25)).
  `GET /timesheets/active` and `GET /timesheets/recent` are declared as `TimesheetCollectionExpanded`
  in Kimai's `src/API/TimesheetController.php`. That schema carries the `Expanded` serializer group,
  so `project`, `activity` and `user` arrive as objects rather than ids. Both were parsed with
  `TimesheetEntity`, whose relations are typed `int`, so Pydantic rejected the entire response with
  three `int_type` errors — the request itself had succeeded, the data was only ever visible inside
  the error.
  - New `TimesheetExpanded`, `ProjectExpanded` and `ActivityExpanded` models describe the `Expanded`
    schemas. `TimesheetEntity` keeps describing the `Not_Expanded` ones (`GET /timesheets`,
    `GET /timesheets/{id}`, create, update) and is unchanged. `client.get_active_timesheets()` and
    `client.get_recent_timesheets()` now return `TimesheetExpanded`.
  - Modelling the shape was chosen over coercing it away. A `mode="before"` validator mapping each
    relation to `v["id"]` would have parsed fine (it discards the nested dict before anything
    validates it), but it would also have discarded exactly what the endpoint was already sending.
    The expansion is recursive (the project carries its customer, and the activity carries a project
    which carries that customer again), and `timer action=active` now uses it: it prints
    `Customer / Project` and the activity name instead of interpolating bare ids.
  - `timer action=recent` was never affected — its handler builds a `TimesheetFilter` and calls
    `get_timesheets()`, so it reads the plain collection endpoint. The defect in
    `get_recent_timesheets()` was latent and is fixed alongside it.
  - `scripts/audit_api_models.py` reported clean throughout, because it mapped every Timesheet alias
    onto `TimesheetEntity` and compares field *names* only: an `activity` that arrives as an object
    still has the right name. The `Expanded` aliases now point at the new models, and
    `TimesheetExpanded` is mapped for the first time. A type-level assertion on relation fields would
    catch this class of gap in general; that is left as a follow-up.

- **Every project create/update carrying a date, and every date-filtered project listing, raised
  `AttributeError`** ([#25](https://github.com/glazperle/kimai_mcp/pull/25)).
  `ProjectEditForm.start`/`end` and `ProjectFilter.start`/`end` are declared
  `str` ("Format: YYYY-MM-DD"), but `create_project`, `update_project` and `get_projects` called
  `.isoformat()` on them, so anything setting a project timeframe failed outright with
  `'str' object has no attribute 'isoformat'`. The calls were also redundant:
  `model_dump()` had already placed those strings in the payload. Removed.
  - Same shape as the `timer action=active` defect above (a model declaring one type while the
    code assumes another), but a separate code path, so it is fixed separately.
  - **A project's `start`/`end`/`orderDate` take a different format per action**, which the `entity`
    tool schema now states: `YYYY-MM-DD` to create, the full `YYYY-MM-DDTHH:MM:SS` to update, which
    answers "Please enter a valid date." to a date-only value. This is Kimai's asymmetry, not ours:
    `ProjectController` binds the form with `DATE_ONLY_FORMAT` on POST and the HTML5 `DATE_FORMAT`
    on PATCH, and projects are the only entity where the two differ. Fixing the crash without
    documenting this would only have moved the failure from `AttributeError` to a Kimai 400.

## [2.16.0] - 2026-08-11

Ports the server to MCP Python SDK 2.x, catches up with Kimai 2.62 - 2.65, and fixes a group of defects a review of the port surfaced. Several of them are long-standing and silent: the tool reported success while the field never reached Kimai.

### Fixed

- **Aliased fields passed by their Python name were silently dropped.** No model set `populate_by_name`, so Pydantic ignored the field name and `model_dump(by_alias=True)` left the field out entirely. Four call sites were affected: `absence action=create` with `halfDay` **booked a full day** off the user's vacation quota; `rate action=add` dropped `isFixed` and `internalRate`, so a fixed rate was **created as an hourly one**; `timesheet action=create` never sent `break`, the field CLAUDE.md documented as supported; and `order_by` was dropped from customer, project and activity listings, so results came back sorted by Kimai's default column while `order=DESC` still applied. Every case answered "created"/"updated" as if it had worked. All models now derive from a `KimaiModel` base that accepts both spellings; the wire format is unchanged.
- **Tool arguments are validated against the tool schema again.** SDK 1.x ran `jsonschema.validate(arguments, inputSchema)` server-side and answered `Input validation error: ...`; SDK 2.x dropped it (jsonschema is client-side only there), and the constructor-based handler registration inherits that. Since the entity `data` sub-schemas are `additionalProperties: false` while the Pydantic forms ignore extras, a typo like `{"langauge": "de"}` sent an **empty PATCH** and reported `Updated Customer: ...`. `tools/registry.py::validate_arguments` restores the check for both transports.
- **OIDC: `require_verified_email` was a no-op with real IdPs.** The guard skipped the unverified `email` claim and then accepted the same address from `preferred_username`/`upn` one iteration later. Entra ID, Keycloak, Auth0 and Okta all emit those next to `email`, so an IdP account with an unverified address could map to another user's slug. A token whose `email` claim is not asserted as verified is now rejected for identity mapping entirely. Deployments whose `identity_claims` do not include `email`, and tokens that carry no `email` claim at all, are unaffected, as is the `--oidc-allow-unverified-email` opt-out.
- **Rotating a refresh token orphaned the old access token.** It stayed in the token store while both pairing maps dropped it, so `revoke_token` could no longer reach it and it kept authenticating until its TTL expired, one unrevocable bearer token per refresh. Revocation now terminates access as documented.
- **On-demand session initialization produced a permanently broken endpoint.** A user whose startup init failed (Kimai briefly unreachable) got a fresh `StreamableHTTPSessionManager` whose `run()` was never entered, which answers `Task group is not initialized` on every request, and the session was then cached in that state. Session managers now run in their own supervised task, which is also what anyio requires: the task that enters the manager's task group has to be the one that exits it. The corresponding test drives a real request through the healed session instead of only asserting that an attribute is set.
- **`session_idle_timeout` is set to 30 minutes.** SDK 2.x added it and defaults it to `None`, which reclaims a session only when its transport crashes, so a cleanly closed session leaked a transport and a task on every reconnect.
- **Exceptions could escape `_call_tool` as protocol errors.** `_ensure_client()` ran outside the try block, so a failure constructing the HTTP client (e.g. an unreadable CA bundle passed to `--ssl-verify`) surfaced as a JSON-RPC error rather than the `is_error` result of #18, and every later call failed the same way.
- **A mixed-offset date filter failed the whole timesheet listing.** The year-breakdown heuristic subtracts the two bounds; with one bound carrying a UTC offset and the other not, that raises `TypeError`, which the `ValueError`-only suppression introduced with the ruff cleanup did not catch. The heuristic is best effort again and simply leaves the breakdown off.
- **Multi-chunk absence creation hid API errors.** Splitting a long absence wrapped `KimaiAPIError` into a plain tool error, discarding the status code, the validation details and the 403 permission hint that the single-chunk path reports.
- **`analyze_project_team` answered with interpreter errors** such as `Error: 'begin'` for a missing argument, because required arguments were read above the try block.
- **A rejected conditional field now explains itself.** Kimai builds its API forms from the enabled features, so `break` only exists on the timesheet form when "Break time" is on (Settings > Timesheet). Since the alias fix above means the field is now really sent, an instance with that setting off answers `This form should not contain extra fields.` without naming a field. `format_api_error()` says what to do about it, and the tool schema states the requirement. Found by running the write paths against a real instance that has break time disabled.

### Added

- **MCP protocol revision 2026-07-28.** With SDK 2.x the server speaks the current revision and still serves every earlier one from the same code, so 2025-era clients (including current Claude Desktop builds) and 2026-era clients both work without configuration. (#21)
- **The complete customer field set.** `language` and `invoiceEmail` are new in Kimai 2.63 ([kimai/kimai#5857](https://github.com/kimai/kimai/pull/5857), [#5855](https://github.com/kimai/kimai/pull/5855)), but the model stopped at the `Default` serializer group in general, so `vatId`, the structured address (`addressLine1`-`3`, `postCode`, `city`), `contact`, `email`, `buyerReference` and the budget fields were parsed away even on `action=get`. All of them are now read and rendered, and `language`/`invoiceEmail` are writable on `create`/`update` (the customer `data` schema is `additionalProperties: false`, so they need explicit schema entries to be sendable at all).
- **`metaFields` on listings.** Kimai puts them in the `Default` group, so every list response carries them, but only the `*Extended` models declared the field: custom fields were dropped from every `list` result for customers, projects and activities. The base models parse them now.
- **The fields every other model was dropping**, found by auditing the models against Kimai's own schema definitions and confirmed against a live 2.65 instance: `teams` on customers, projects and activities (who has access, previously invisible); `start`, `end`, `orderDate`, `orderNumber`, `parentTitle` and the budget on projects; `parentTitle`, `teams` and the budget on activities; `email`, `accountNumber`, `avatar`, `systemAccount`, `initials`, `language`, `locale`, `timezone` on users; `invoiceFilename` on invoices; `memberships` on the user entity. Projects and activities now show the customer/project name, the timeframe, the order number, the budget and the teams; customers show their teams. `color-safe` and `apiToken` stay unmodelled on purpose, documented in `models.py` and in both audit scripts.
- **`scripts/audit_api_models.py`** compares the models against Kimai's schema definitions (`nelmio_api_doc.yaml` plus the entity sources at a given tag) with no instance needed, and **`scripts/verify_against_kimai.py`** checks the same against a running server using GET requests only, so it is safe to point at production. Both exit non-zero on a gap; run them after each Kimai release. This replaces the placeholder snippet that used to stand in for API-compliance testing.
- **Full-detail customer listings**: `entity type=customer action=list filters={"full": true}` maps to the `full=1` parameter added in Kimai 2.62, which adds exactly `vatId` and the structured address. It needs the `details_customer` permission and Kimai silently returns the short form without it rather than failing. `language` and `metaFields` come back without `full` (they are in `Default`), while `email`, `contact`, `invoiceEmail`, `buyerReference` and the budget are `Customer_Entity` only and never appear in a listing regardless of `full`.
- **`tests/test_mcp_protocol.py`**: drives both transports through a real in-memory MCP client session (connect, `tools/list`, `tools/call`, every error path, unknown tool, advertised capability and version) across both protocol eras, 28 cases. Issue #21 was a crash in `__init__`, which no handler-level unit test could ever see; this closes that gap for future SDK bumps.
- **`tests/test_review_regressions.py`**: one test per defect listed above, each stating the observable failure it prevents.
- CI smoke-tests the console scripts **and constructs both servers**, since `--help` exits in `parse_args()` before any server object exists and would not have caught #21. The matrix now also covers Python 3.11 and 3.14 (3.14 is what the published Docker image runs).

### Changed

- **Requires `mcp>=2.0,<3`.** Handlers are registered through the `Server(...)` constructor (`on_list_tools`/`on_call_tool`) instead of the removed decorators, take `(ctx, params)`, and return `ListToolsResult`/`CallToolResult`. SDK 2.x no longer wraps a bare content list, so both transports pass handler output through the new `tool_result()` helper. Protocol model fields are snake_case now (`input_schema`, `is_error`); the tool definitions and `error_result()` follow suit. The `mcp.server.auth.*` surface used by `oauth.py` and `StreamableHTTPSessionManager` are unchanged, so OAuth 2.1, DCR, PKCE and the legacy slug endpoints behave exactly as before.
- `team_access action=revoke` documents that **Kimai 2.65** additionally requires the `permissions` permission on the target customer/project/activity; a token that could revoke on 2.64 may now receive a 403 (the existing permission hint covers it).
- `entity type=user action=set_preferences` documents that **Kimai 2.63** guards work-contract preferences more strictly, so a 403 means a missing permission, as opposed to the 404 that signals an un-initialized contract on Kimai < 2.61.
- Documentation is tracked against Kimai 2.65, and the local API-documentation export referenced in CLAUDE.md is flagged as a December 2025 snapshot.
- **The lint baseline is declared in `pyproject.toml` instead of being whatever the tool defaults to.** A `[tool.ruff]` section now records the line length, keeps ruff's default rule set as the base, and extends it with `C4`, `N`, `PT` and `PTH` (20 findings fixed: `open()` to `Path.open()`, tuple parametrize names, compound asserts, a shouting local constant). The families left out (`ANN`, `D`, `TRY`, `EM`, `ARG`, `TID`) are listed with the reason and the finding count each would add, so excluding them is a recorded decision rather than an accident.
- `fastapi` dropped from the `[server]` extra: the deleted SSE server was its only importer, the streamable server is plain Starlette (which `mcp` brings) plus uvicorn.
- The German absence labels used by the attendance report are the ones from `AbsenceAnalytics` instead of a byte-identical private copy, so the two reports cannot drift apart.

### Removed

- **The SSE server and its `kimai-mcp-server` command.** It had been documented as deprecated and **non-functional** since v2.12.0: the SSE transport was dropped from the MCP specification in favour of Streamable HTTP, and the transport wiring in `sse_server.py` was already broken, so the command printed a warning and could not serve a client. (The MCP SDK does still ship `mcp.server.sse`; the removal is about this project's dead code, not about the SDK.) Use `kimai-mcp-streamable` for remote access. The `SessionManager`/`SessionConfig` helpers in `security.py` are removed with it, since only the SSE server used them. The `docker-compose.yml` service keeps its name and is unaffected: it runs `kimai-mcp-streamable`.

## [2.15.1] - 2026-08-11

Hotfix release: new installations were broken. No functional changes to the tools.

### Fixed

- **Server no longer crashes on startup with MCP SDK 2.0.0.** The dependency was declared as `mcp>=1.27.0` without an upper bound, so a fresh install resolved to SDK 2.0.0 (released 2026-07-28), whose low-level `Server` no longer has the `list_tools()`/`call_tool()` decorators. `KimaiMCPServer.__init__` therefore died with `AttributeError: 'Server' object has no attribute 'list_tools'` before the MCP handshake, and every client reported the server as failed. The dependency is now capped at `mcp>=1.27.0,<2`. The port to the SDK 2.x API (and with it protocol revision 2026-07-28) follows in 2.16.0. (#21)
- **CI was red on every pull request.** ruff 0.16.0 grew its default rule set from 59 to 413 rules; with no ruff configuration and no version pin (`ruff>=0.1.0`) the workflow always installed the newest release, so `ruff check src/` reported 806 findings and blocked unrelated PRs, including Dependabot's.

### Changed

- **The new ruff defaults are now the project's lint baseline.** 786 findings were auto-fixed (PEP 604 unions, builtin generics, import order, f-string conversions); the remaining 51 were fixed or suppressed at the individual site with a stated reason, so a new blind `except Exception` still shows up in CI. ruff is pinned to `>=0.16,<0.17`. (2.16.0 adds the explicit `[tool.ruff]` section on top of this.)
- **Dependency majors are capped** (`mcp<2`, `httpx<1`, `pydantic<3`, `python-dotenv<2`). Dependabot only files a PR when it can change a constraint, so with lower bounds only it never reported a single Python update for this project, which is how the breaking `mcp` 2.0 release went unnoticed until it broke installs.
- **Strict `YYYY-MM-DD` parsing lives in one place** (`tools/dates.py`) instead of being copy-pasted across `absence_manager` and `calendar_meta`. As a side effect, `absence action=create` with an unparsable `date`/`end` now returns a proper tool error instead of letting a raw `ValueError` escape.
- Timestamps that intentionally use local time (Claude Desktop config backup name, absence attendance "today", timer elapsed calculation) say so explicitly instead of relying on a naive `datetime.now()`.
- CI lints `tests/` as well and runs Python 3.13 in addition to 3.10 and 3.12; `actions/setup-python` bumped to v7. (#20)
- `requirements.txt` removed: no workflow or Dockerfile used it and it still pinned `mcp>=0.9.0`, contradicting `pyproject.toml`.

## [2.15.0] - 2026-06-30

### Changed

- **In-handler tool errors are now reported with `isError=true`.** v2.14.0 only marked caught exceptions; this extends the same behavior to the validation, unknown-action/type, and unsupported-operation conditions that handlers previously returned as a normal `Error: ...` `TextContent` (e.g. missing required parameters, invalid date formats, "Invoice creation is not supported", "Users cannot be deleted", unknown tool). Handlers now `raise ToolError` (new `tools/errors.py`), which both transports' `_call_tool` convert to a `CallToolResult(isError=True)` via the shared `error_result()` helper. The error message text is unchanged. (#18)
- Batch operations that partially succeed (the `✓ Succeeded / ✗ Failed` summaries) and informational output (e.g. the timesheet `user_guide`, "No absences found") remain successful results, since they are not tool failures.

## [2.14.0] - 2026-06-30

### Fixed

- **`entity` create/update raised `'MetaField' object has no attribute 'get'`** for projects, customers, and activities with custom meta fields. `create`/`update` return the `*Extended` models, whose `meta_fields` holds `MetaField` objects rather than dicts; the `serialize_*` branch was inverted and called dict's `.get()` on them. The entity is created before serialization, so the write succeeded despite the error. `list`/`get` were unaffected. (#17)
- **Tool execution errors are now reported with `isError=true`** so programmatic MCP clients can detect failures. Both transports (`server.py` and `streamable_http_server.py`) previously caught exceptions into a plain `TextContent` and returned a successful `CallToolResult` (`isError` unset), so a proxying gateway could not distinguish a `404`/crash from a normal payload. A shared `error_result()` helper now returns `CallToolResult(isError=True)` from the caught-exception paths and the streamable "client not initialized" guard, preserving the existing `format_api_error` message. (#18)

## [2.13.1] - 2026-06-19

Build and CI maintenance only; no functional or API changes.

### Fixed

- **Dockerfile is now resilient to Python base-image bumps.** The production stage copied installed packages from a hardcoded `/usr/local/lib/python3.11/site-packages` path, so any base-image bump (e.g. the Dependabot `python:3.11-slim` → `python:3.14-slim` update) broke the build with `"/usr/local/lib/python3.11/site-packages": not found`. The stage now copies `/usr/local` wholesale, which is version-agnostic, and the base image is bumped to `python:3.14-slim`.

### Changed

- **CI/CD action versions bumped** via Dependabot (#16): `actions/checkout` v4 → v7, `actions/setup-python` v5 → v6, `actions/upload-artifact` v4 → v7, `actions/download-artifact` v4 → v8, `docker/setup-buildx-action` v3 → v4, `docker/login-action` v3 → v4, `docker/metadata-action` v5 → v6, `docker/build-push-action` v5 → v7.

## [2.13.0] - 2026-06-19

Adds an optional OIDC federated-login backend for the Streamable HTTP server (#14) and refines the Work Contract setup guidance ([kimai/kimai#5751](https://github.com/kimai/kimai/issues/5751)). No breaking changes; the default `local` login behavior is unchanged.

### Added

- **Optional OIDC federated login for the Streamable HTTP server.** The server stays the OAuth 2.1 authorization server toward Claude.ai (same opaque tokens, DCR, PKCE) but can delegate the **login step** to any standard OpenID Connect provider (Microsoft Entra ID / Azure AD, Keycloak, Auth0, Google, Okta, …): `/authorize` redirects to the provider, the returned `id_token` is verified (JWKS signature, `iss`/`aud`/`exp`/`nonce`) and mapped to a configured user.
  - Enabled with `--auth-backend oidc`; configured via `--oidc-issuer`, `--oidc-client-id`, optional `--oidc-client-secret` (prefer `KIMAI_MCP_OIDC_CLIENT_SECRET`), `--oidc-scopes` (default `openid email profile`), `--oidc-identity-claim` (default `email`), `--oidc-discovery-url`. All have `KIMAI_MCP_OIDC_*` env equivalents.
  - Map each identity to a Kimai user via the new `oidc_identity` field in `users.json` (or `KIMAI_USER_<SLUG>_OIDC_IDENTITY`), matched case-insensitively against the identity claim.
  - Redirect URI to register at the provider: `<public-url>/oauth/oidc/callback`. Requires the `[server]` extra (pulls in `PyJWT[crypto]`). While OIDC is active, the built-in slug login form is not exposed.
  - When mapping by `email`, the `id_token` must assert `email_verified: true` (override with `--oidc-allow-unverified-email` for providers that only issue verified emails).

### Changed

- **`entity` `set_preferences` 404 hint** now leads with the real fix: upgrade Kimai to the release containing the work-contract auto-init fix (**≥ 2.61.0**, [kimai/kimai#5894](https://github.com/kimai/kimai/pull/5894)), which initializes work-contract preferences automatically. The Kimai-UI workaround is kept as a fallback for older servers (< 2.61.0). When the failing request includes `hours_per_week`, the hint adds that this preference is not auto-initialized (set `work_contract_type="week"` first).
- **Docs** (`CLAUDE.md`, `examples/usage_examples.md`) note that on Kimai ≥ 2.61.0 `set_preferences` works without configuring the work contract in the UI first, including the `hours_per_week` caveat.

## [2.12.1] - 2026-06-12

Follow-up patch addressing the points left open in 2.12.0. No breaking changes.

### Fixed

- **OAuth refresh tokens** now preserve their resource/audience binding across rotations (previously dropped to `None` after the first refresh) and are rejected when presented with a mismatched `client_id` (cross-client misuse).
- **OAuth client store** is no longer unbounded: dynamically registered clients are evicted after 30 days of inactivity (last-seen renewed on use) or once their secret expires; the state file is rewritten once after pruning.
- **Streamable HTTP server** now (re)initializes a user session on demand. A configured user whose startup init failed (e.g. Kimai briefly unreachable) no longer stays in a permanent error loop until the next restart; the endpoint returns 503 (was 403) while no session can be established.

### Changed (internal, no behavior change)

- Both servers now share a single tool registry (`tools/registry.py`) for the tool list and name→handler dispatch, removing the duplicated dispatch tables that could drift apart.
- `meta` tool uses a uniform handler map; invoice is no longer a special case.
- Comment client methods consolidated (8 → 4, parameterized by entity); `user_discovery` reuses the shared `execute_batch` helper.

## [2.12.0] - 2026-06-12

### Upgrade Notes

Nothing breaks for existing setups, but please note:

- **Dependency bump**: `mcp>=1.27.0` is now required (was `>=0.9.0`). `pip install --upgrade kimai-mcp` handles this automatically.
- **Streamable HTTP server**: Your existing `/mcp/{slug}` URLs keep working, but they are now deprecated in favor of OAuth 2.1 (see below). The server logs a warning at startup if a slug has low entropy — treat slug URLs like passwords or migrate to OAuth. Use `--disable-legacy-slugs` to turn slug URLs off entirely.
- **users.json**: The `kimai_user_id` field never had any effect and has been removed. Files that still contain it keep loading (the field is ignored). Slugs must match `[a-zA-Z0-9_-]+`; anything else is now rejected at startup.
- **SSE server (`kimai-mcp-server`) is deprecated**: It was non-functional (broken transport wiring) and now prints a deprecation warning. Migrate remote setups to `kimai-mcp-streamable`.
- **`--kimai-user` / `KIMAI_DEFAULT_USER` is deprecated**: It never had any effect; it is still accepted but ignored (with a warning). Remove it from your configs.
- **Error output format changed**: API errors returned to the MCP client now include the HTTP status, validation details, and a permission hint on 403. Only relevant if you parse error strings.
- **Kimai server version requirements for new features**: the `comment` tool requires Kimai 2.57+, invoice meta fields require Kimai 2.56+. Everything else works with older Kimai versions as before.

### Added

- **OAuth 2.1 for the Streamable HTTP server** (Claude.ai Connectors)
  - New protected `/mcp` endpoint (no slug) with Bearer-token authentication
  - Dynamic Client Registration, mandatory PKCE (S256), refresh-token rotation
  - Login form at `/oauth/login` (user slug + new per-user `auth_secret` in users.json or `KIMAI_USER_<SLUG>_AUTH_SECRET`)
  - New CLI options / env vars: `--public-url` (`KIMAI_MCP_PUBLIC_URL`), `--trusted-proxy` (`KIMAI_MCP_TRUSTED_PROXIES`), `--disable-legacy-slugs` (`KIMAI_MCP_DISABLE_LEGACY_SLUGS`), `--oauth-state-file` (`KIMAI_MCP_OAUTH_STATE_FILE`)
- **New `comment` tool** (12th tool): list/create/delete/pin comments on projects and customers (Kimai 2.57+)
- **Invoice meta fields**: `meta` tool now supports `entity: "invoice"` (Kimai 2.56+); all fields are sent in a single request
- Dispatch smoke tests covering every tool action against a spec'd client mock, plus OAuth/security test suites

### Fixed

- **Five completely broken tool actions** (called non-existent client methods or wrong signatures): `timesheet export_toggle`, `timesheet batch_export`, `absence batch_approve`, `entity invoice list`, `entity holiday list`, and `meta update` (passed a list where the API client expects single fields)
- `entity holiday list` / holiday calendar returned 400 from Kimai because dates were sent date-only; they now use full ISO datetime (verified against Kimai 2.60.0)
- `timer active` crashed with a timezone error as soon as a timer was running
- Tool outputs contained literal `\n` text instead of line breaks (~270 occurrences)
- Rate listing never showed internal rate and fixed/hourly type; absence listing never showed end date and half-day flag (wrong attribute names)
- `entity project list` ignored the `term` search filter
- Broken JSON schema keyword (`allOff`) disabled conditional validation in the `entity` tool
- Auto-pagination in the client was unreachable from the `timesheet` tool and ignored singular entity filters
- MCP handshake reported hardcoded version 2.0.0 instead of the package version
- httpx client leak when a user session failed to initialize (Streamable HTTP server)
- Rate-limiter and enumeration-protection cleanup never ran (unbounded memory growth)
- `X-Forwarded-For` was trusted unconditionally, allowing rate-limit bypass; now only honored behind a configured `--trusted-proxy`

### Changed

- Centralized error handling: API errors now reach the client with status code, validation details, and a 403 permission hint (relevant since Kimai 2.57/2.58 enforce permissions more strictly)
- Performance: `user_scope="all"` operations (absences, statistics, attendance, bulk lock/unlock) now run user lookups and per-user requests in parallel; shared user-discovery helper replaces six duplicated code paths; `config type=all` fetches in parallel; tag listing filters server-side
- `analyze_project_team` stops fetching at the dataset limit instead of discarding data afterwards, and searches projects server-side

### Deprecated

- SSE server (`kimai-mcp-server`) — non-functional, use `kimai-mcp-streamable`
- `--kimai-user` / `KIMAI_DEFAULT_USER` — never had any effect
- `/mcp/{slug}` URLs on the Streamable HTTP server — use OAuth at `/mcp`

### Removed

- `kimai_user_id` from users.json / `KIMAI_USER_*_USER_ID` env vars (dead configuration)
- `sse-starlette` dependency (unused)

## [2.11.3] - 2026-04-21

### Fixed

- Timesheet list no longer crashes when `begin`/`end` filters are missing (#12, #13)

## [2.11.2] - 2026-01-07

### Fixed

- Version is imported from `__init__.py` instead of being hardcoded in `server.py`

## [2.11.1] - 2026-01-01

### Changed

- Better work contract error handling

## [2.10.0] - 2025-12-31

### Added

- **User Preferences Management** - New `set_preferences` action for user entities in the `entity` tool
  - Configure work contracts (weekly or daily hours)
  - Set vacation days and public holiday groups
  - Define contract start/end dates
  - Set user rates (hourly/internal)
  - Supports both "week" type (total hours) and "day" type (per-weekday hours)
- New client method `update_user_preferences()` for PATCH `/api/users/{id}/preferences`
- New `UserPreference` Pydantic model for preference name-value pairs
- Documentation for all work contract preferences in `examples/usage_examples.md`

### Changed

- `entity` tool now accepts `preferences` parameter for user type with `set_preferences` action

## [2.9.0] - 2025-12-30

### Added

- **Comprehensive Security Module** - New `security.py` with enterprise-grade security features
  - **Rate Limiting**: Token bucket algorithm to prevent DoS and brute-force attacks (configurable via `--rate-limit-rpm`)
  - **Session Management**: Maximum concurrent sessions and TTL-based expiration (configurable via `--max-sessions`, `--session-ttl`)
  - **Security Headers**: Automatic X-Content-Type-Options, X-Frame-Options, X-XSS-Protection headers
  - **Enumeration Protection**: Random delays on 404 responses and automatic blocking after excessive failed requests
- New CLI arguments for security configuration:
  - `--rate-limit-rpm`: Requests per minute per IP (default: 60, 0 to disable)
  - `--max-sessions`: Maximum concurrent sessions (default: 100, SSE server only)
  - `--session-ttl`: Session timeout in seconds (default: 3600, SSE server only)
  - `--require-https`: Enforce HTTPS connections (SSE server only)
- Environment variable support: `RATE_LIMIT_RPM`, `MAX_SESSIONS`, `SESSION_TTL`, `REQUIRE_HTTPS`
- Unit tests for all security components in `tests/test_security.py`

### Changed

- **CORS Security Fix**: `allow_credentials=False` when using wildcard origins (`*`) to prevent credential theft
- **Removed X-Session-ID Header**: Session IDs no longer exposed in HTTP response headers

### Removed

- **`/users` Endpoint** (Streamable HTTP Server): Removed to prevent user/endpoint enumeration attacks
- **User slugs in `/health` response** (Streamable HTTP Server): Now only returns `user_count` instead of full user list

### Security

- Fixed potential session hijacking via overly permissive CORS configuration
- Fixed unbounded session growth that could lead to memory exhaustion
- Fixed timing-based user enumeration via 404 response times
- Added protection against brute-force attacks on MCP endpoints

### Migration Notes

- The `/users` endpoint is no longer available - administrators should track user slugs separately
- Health check response format changed: `users` array replaced with `user_count` integer
- Rate limiting is enabled by default (60 req/min) - set `--rate-limit-rpm=0` to disable

## [2.8.0] - 2025-12-30

### Added

- **Streamable HTTP Server for Claude.ai Connectors** - New `streamable_http_server.py` enables integration with Claude.ai custom connectors
  - Works with Claude.ai web and mobile apps
  - Multi-user support with per-user endpoints (`/mcp/{user_slug}`)
  - Server-side Kimai credential management via `users.json`
- **User Configuration System** - New `user_config.py` for managing multiple user credentials
  - JSON-based configuration file (`config/users.json`)
  - Support for per-user Kimai URL, token, and settings
- New CLI entry point `kimai-mcp-streamable` for running the Streamable HTTP server
- Example configuration template `config/users.example.json`

### Changed

- Docker default command changed from `kimai-mcp-server` to `kimai-mcp-streamable`
- Docker Compose now mounts `config/users.json` for user configuration

### Migration Notes

- Existing SSE server users: No changes required, use `kimai-mcp-server`
- Docker users: Default behavior changed to Streamable HTTP - override CMD if SSE is preferred

## [2.7.0] - 2025-12-29

### Added
- **Remote MCP Server with HTTP/SSE Transport** - New `sse_server.py` enables remote deployment of the MCP server, allowing multiple clients to connect via HTTP/SSE
- **Per-Client Kimai Authentication** - Each client can now use their own Kimai credentials when connecting to the remote server
- **Docker Support** - Complete Docker deployment with multi-architecture images (amd64/arm64)
  - New `Dockerfile` for containerized deployment
  - New `docker-compose.yml` for easy orchestration
  - GitHub Actions workflow for automatic Docker image publishing to GHCR
- **Deployment Documentation** - Comprehensive guide in `DEPLOYMENT.md` for remote server setup
- **Release Process Documentation** - Step-by-step release guide in `RELEASING.md`
- New CLI entry point `kimai-mcp-server` for running the SSE server

### Changed
- Added `[server]` optional dependencies in `pyproject.toml` for FastAPI, Uvicorn, and SSE-Starlette

## [2.6.0] - 2024-12-XX

### Added
- Batch operations for absences, timesheets, and entities
- Auto-split for absences exceeding 30-day limit
- Attendance action to show who is present today
- Absence analytics and improved permission handling

### Fixed
- Filter attendance to show only active employees
- Auto-split year-crossing absences for Kimai compatibility

## [2.5.x] - 2024-12-XX

### Added
- Attendance tracking features
- CLI improvements with `--help`, `--version`, and `--setup` wizard

### Fixed
- Correct `user_scope='all'` handling for timesheets and absences

## [2.3.x] - 2024-XX-XX

### Added
- Consolidated tools architecture (73 tools → 10 tools)
- Universal entity handler for CRUD operations
- Smart user selection with `user_scope` enum

### Changed
- 87% reduction in tool count while maintaining all functionality

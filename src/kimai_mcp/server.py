"""Kimai MCP Server implementation with consolidated tools."""

import argparse
import asyncio
import json
import logging
import os
import platform
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kimai_mcp import __version__

# Load environment variables from .env file if it exists
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from mcp.server import NotificationOptions, Server
from mcp.server.context import ServerRequestContext
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
)

from .client import KimaiAPIError, KimaiClient
from .tools.errors import ToolError

# Shared tool registry (single source of truth for both servers)
from .tools.registry import all_tools, dispatch_tool

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


_SECRET_KEYS = ("password", "token", "secret")


def redact_secrets(value: Any) -> Any:
    """``value`` with the values of password, token and secret keys masked, for a log line.

    ``entity type=user action=create`` carries ``plainPassword`` and
    ``plainApiToken``; a failed call used to write them to the log.
    """
    if isinstance(value, dict):
        return {
            k: "***" if any(word in str(k).lower() for word in _SECRET_KEYS) else redact_secrets(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_secrets(v) for v in value]
    return value


def format_api_error(e: KimaiAPIError) -> str:
    """Format a KimaiAPIError for the MCP client, including validation details."""
    text = f"Kimai API Error: {e.message} (Status: {e.status_code})"
    endpoint = e.endpoint or ""
    method = (e.method or "").upper()
    timesheet_write = endpoint.startswith("/timesheets") and method in ("POST", "PATCH", "DELETE")
    if e.status_code == 403:
        text += "\nThe API token lacks permission for this operation (Kimai enforces team/user permissions strictly)."
        if timesheet_write:
            text += (
                " On Kimai 2.66+ a 403 on a timesheet write (create/edit/stop/restart/duplicate/delete) can also "
                "mean the record begins on or before the project's lock date ('lockedUntil', see entity "
                "type=project action=get), which not even admins can override. Move the begin past the lock date, "
                "or set the project's lockedUntil to an earlier day (an empty string clears it)."
            )
    details = json.dumps(e.details, ensure_ascii=False, default=str) if e.details else ""
    if "project is locked until" in details:
        text += (
            "\nThe project has a lock date (project field 'lockedUntil', Kimai 2.66+): timesheets beginning on or "
            "before that day cannot be created or moved there, admins included. Choose a later begin, or move the "
            "lock to an earlier day with entity type=project action=update id=<project> data={lockedUntil: ...} "
            "(needs edit permission on the project; an empty string clears it). Setting a later date locks more."
        )
    if e.status_code in (404, 405) and "No route found" in (e.message or ""):
        # Symfony's router answers this when the route does not exist at all,
        # which for this client means the Kimai version is too old for it.
        text += (
            "\nThis endpoint does not exist on this Kimai version. Routes added recently: PATCH /api/invoices/{id} "
            "(invoice update) needs Kimai 2.68+, DELETE /api/invoices/{id} and the /api/favorites/timesheets "
            "endpoints need 2.66+, comments need 2.57+, invoice meta fields 2.56+. Check 'config' for the version "
            "and upgrade Kimai, or use the Kimai UI."
        )
    if e.status_code == 404 and (
        (method == "GET" and endpoint.startswith(("/absences", "/public-holidays")))
        or (method == "POST" and endpoint == "/absences")
    ):
        # A production Kimai answers a missing route with a bare "Not Found",
        # not "No route found", and so does the plugin for its own refusals.
        text += (
            "\nAbsences and public holidays come from Kimai's WorkContract plugin, which is not part of core "
            "Kimai: without it these endpoints do not exist. With it, a 404 here means an unknown user ID or "
            "holiday group, a begin date after the end date, or an unknown language."
        )
    if "should not contain extra fields" in details:
        # Kimai builds its API forms from the enabled features, so a field can
        # be valid on one instance and rejected on the next. The message names
        # no field, which makes a bare 400 hard to act on.
        text += (
            "\nThe instance rejected a field that this tool sent, because the form Kimai "
            "built for this token does not contain it. Two usual causes: 'break' on a "
            "timesheet, which only exists when 'Break time' is enabled under "
            "Settings > Timesheet; and 'budget' / 'timeBudget' / 'budgetType' on a "
            "customer, project or activity, which Kimai only adds when the token holds "
            "the 'budget' resp. 'time' permission for that entity (budget_project, "
            "time_project, ...). For a timesheet, 'billable' is only present when the "
            "token has edit_billable_own_timesheet or edit_billable_other_timesheet, "
            "and 'begin' / 'end' are absent in punch-in/out tracking mode unless the "
            "token has view_other_timesheet. On a user, 'avatar' exists only when the "
            "instance enables theme.avatar_url, which is off by default, and 'email' is "
            "absent on the token's own account since Kimai 2.78 (even unchanged; change it "
            "in the Kimai UI). On a customer, "
            "'address' exists only when that customer already has a legacy address; use "
            "addressLine1-3 / postCode / city. "
            "On action=update also 'teams' (bound on create only; use team_access) and "
            "'project' on a global activity. Retry without that field, or grant the "
            "permission."
        )
    if details:
        text += f"\nDetails: {details}"
    return text


def error_result(text: str) -> CallToolResult:
    """Wrap an error message so MCP clients can detect the failure.

    Returns a CallToolResult with is_error=True, which is how the MCP spec
    wants a failed tool execution reported (as opposed to a protocol-level
    error, or a successful result that merely contains the word "Error").
    """
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        is_error=True,
    )


def tool_result(content: list[TextContent]) -> CallToolResult:
    """Wrap a handler's content blocks in a successful CallToolResult.

    SDK 2.x no longer wraps a bare content list returned from a handler, so
    both transports go through this helper.
    """
    return CallToolResult(content=list(content))


class KimaiMCPServer:
    """Kimai MCP Server with consolidated tools (73 → 12 tools)."""

    def __init__(self, base_url: str | None = None, api_token: str | None = None,
                 default_user_id: str | None = None,
                 ssl_verify: bool | str | None = None):
        """Initialize the consolidated Kimai MCP server.

        Args:
            base_url: Kimai server URL (can also be set via KIMAI_URL env var)
            api_token: API authentication token (can also be set via KIMAI_API_TOKEN env var)
            default_user_id: Default user ID for operations (can also be set via KIMAI_DEFAULT_USER env var)
            ssl_verify: SSL verification setting (can also be set via KIMAI_SSL_VERIFY env var):
                - True: Use default CA bundle (default)
                - False: Disable SSL verification (not recommended)
                - str: Path to CA certificate file or directory
        """
        self.client: KimaiClient | None = None

        # SDK 2.x registers handlers through the constructor; the decorator API
        # (server.list_tools()(...)) was removed.
        self.server = Server(
            "kimai-mcp-consolidated",
            version=__version__,
            on_list_tools=self._list_tools,
            on_call_tool=self._call_tool,
        )

        # Configuration - prefer arguments, fallback to environment variables
        self.base_url = (base_url or os.getenv("KIMAI_URL", "")).rstrip('/')
        self.api_token = api_token or os.getenv("KIMAI_API_TOKEN", "")
        if default_user_id or os.getenv("KIMAI_DEFAULT_USER"):
            logger.warning(
                "default_user_id (--kimai-user / KIMAI_DEFAULT_USER) is deprecated and has no effect; "
                "use the user_scope parameter of the individual tools instead."
            )

        # SSL verification - prefer argument, fallback to environment variable
        if ssl_verify is not None:
            self.ssl_verify = ssl_verify
        else:
            ssl_env = os.getenv("KIMAI_SSL_VERIFY", "true").lower()
            if ssl_env == "true":
                self.ssl_verify = True
            elif ssl_env == "false":
                self.ssl_verify = False
                logger.warning("SSL verification is disabled. This is not recommended for production use.")
            else:
                # Treat as path to certificate
                self.ssl_verify = ssl_env

        # Validate configuration
        if not self.base_url:
            raise ValueError(
                "Kimai URL is required (provide via constructor argument or KIMAI_URL environment variable)")
        if not self.api_token:
            raise ValueError(
                "Kimai API token is required (provide via constructor argument or KIMAI_API_TOKEN environment variable)")

    async def _ensure_client(self):
        """Ensure the Kimai client is initialized."""
        if not self.client:
            self.client = KimaiClient(self.base_url, self.api_token, ssl_verify=self.ssl_verify)

    async def _list_tools(
        self,
        ctx: ServerRequestContext,
        params: PaginatedRequestParams | None = None,
    ) -> ListToolsResult:
        """List consolidated MCP tools (12 tools instead of the original 73)."""
        return ListToolsResult(tools=all_tools())

    async def _call_tool(
        self,
        ctx: ServerRequestContext,
        params: CallToolRequestParams,
    ) -> CallToolResult:
        """Handle consolidated tool calls."""
        name = params.name
        arguments = params.arguments or {}

        try:
            # Inside the try: SDK 2.x has no net around the handler, so a failure
            # here (e.g. an unreadable CA bundle) would otherwise leave the
            # handler as a JSON-RPC error instead of an is_error result (#18).
            await self._ensure_client()

            # Route to the shared tool registry
            return tool_result(await dispatch_tool(self.client, name, arguments))

        except ToolError as e:
            # Tool could not fulfill the request (bad input, unsupported op, etc.)
            logger.info(f"Tool error in {name}: {e}")
            return error_result(str(e))
        except KimaiAPIError as e:
            logger.error(f"Kimai API Error in tool {name}: {e.message} (Status: {e.status_code})")
            logger.error(f"Arguments were: {redact_secrets(arguments)}")
            return error_result(format_api_error(e))
        except Exception as e:
            logger.exception(f"Error calling tool {name}")
            logger.error(f"Arguments were: {redact_secrets(arguments)}")
            return error_result(f"Error: {e!s}")

    async def run(self):
        """Run the consolidated MCP server."""
        # Initialize client
        await self._ensure_client()

        # Verify connection
        try:
            version = await self.client.get_version()
            logger.info(
                f"Connected to Kimai {version.version} with 12 consolidated tools")
        except Exception as e:
            logger.error(f"Failed to connect to Kimai: {e!s}")
            raise

        # Name, version and capabilities are derived from the Server instance
        # and its registered handlers.
        options = self.server.create_initialization_options(
            notification_options=NotificationOptions(),
        )

        # Run the server
        from mcp.server.stdio import stdio_server
        async with stdio_server() as (read_stream, write_stream):
            await self.server.run(
                read_stream,
                write_stream,
                options
            )

    async def cleanup(self):
        """Clean up resources."""
        if self.client:
            await self.client.close()


def create_parser() -> argparse.ArgumentParser:
    """Create argument parser for CLI."""
    parser = argparse.ArgumentParser(
        prog="kimai-mcp",
        description="Kimai MCP Server - Time-tracking API integration for Claude Desktop and other MCP clients",
        epilog="Documentation: https://github.com/glazperle/kimai_mcp",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--kimai-url",
        metavar="URL",
        help="Kimai server URL (e.g., https://kimai.example.com)"
    )
    parser.add_argument(
        "--kimai-token",
        metavar="TOKEN",
        help="API authentication token from your Kimai user profile"
    )
    parser.add_argument(
        "--kimai-user",
        metavar="USER_ID",
        help="Deprecated, has no effect (kept for backward compatibility)"
    )
    parser.add_argument(
        "--ssl-verify",
        metavar="VALUE",
        default="true",
        help="SSL verification: 'true' (default), 'false', or path to CA certificate"
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="Interactive setup wizard for Claude Desktop configuration"
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}"
    )
    return parser


def get_claude_config_path() -> Path:
    """Get Claude Desktop config path based on OS."""
    system = platform.system()
    if system == "Darwin":  # macOS
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    elif system == "Windows":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            return Path(appdata) / "Claude" / "claude_desktop_config.json"
        return Path.home() / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
    else:  # Linux and others
        return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def write_config_to_file(config_path: Path, new_config: dict) -> bool:
    """Write config to file, merging with existing and creating backup.

    Returns True on success, False on failure.
    """
    try:
        # Create directory if needed
        config_path.parent.mkdir(parents=True, exist_ok=True)

        # Load existing config or start fresh
        existing = {}
        if config_path.exists():
            # Create backup
            # Local wall-clock time, so the backup name matches what the user
            # sees in their file manager.
            timestamp = datetime.now(timezone.utc).astimezone().strftime("%Y%m%d-%H%M%S")
            backup_path = config_path.with_suffix(f".backup-{timestamp}.json")
            shutil.copy(config_path, backup_path)
            print(f"  Backup created: {backup_path}")

            with config_path.open(encoding="utf-8") as f:
                existing = json.load(f)

        # Merge mcpServers
        if "mcpServers" not in existing:
            existing["mcpServers"] = {}
        existing["mcpServers"]["kimai"] = new_config["mcpServers"]["kimai"]

        # Write merged config
        with config_path.open("w", encoding="utf-8") as f:
            json.dump(existing, f, indent=2)

        print(f"  Configuration written to: {config_path}")
        return True
    # Setup wizard: any failure (permissions, malformed existing config, ...)
    # is reported to the user and turned into a False return.
    except Exception as e:  # noqa: BLE001
        print(f"  Error writing config: {e}")
        return False


def interactive_setup():
    """Interactive setup wizard for Claude Desktop configuration."""
    print()
    print("=" * 50)
    print("   Kimai MCP Server - Setup Wizard")
    print("=" * 50)
    print()

    # Collect configuration
    print("Enter your Kimai configuration:")
    print()

    kimai_url = input("  Kimai Server URL: ").strip()
    if not kimai_url:
        print("\n  Error: Kimai URL is required.")
        return

    api_token = input("  API Token: ").strip()
    if not api_token:
        print("\n  Error: API Token is required.")
        return

    ssl_verify = input("  SSL Verify (true/false/path, default: true): ").strip() or "true"

    # Build config
    args = [f"--kimai-url={kimai_url}", f"--kimai-token={api_token}"]
    if ssl_verify.lower() != "true":
        args.append(f"--ssl-verify={ssl_verify}")

    config = {
        "mcpServers": {
            "kimai": {
                "command": "kimai-mcp",
                "args": args
            }
        }
    }

    # Show config
    config_path = get_claude_config_path()
    print()
    print("-" * 50)
    print("  Claude Desktop config location:")
    print(f"  {config_path}")
    print("-" * 50)
    print()
    print("  Configuration to add:")
    print()
    print(json.dumps(config, indent=2))
    print()

    # Offer to write config
    write = input("  Write to config file? (y/N): ").strip().lower()
    if write == "y":
        print()
        if write_config_to_file(config_path, config):
            print()
            print("  Restart Claude Desktop to apply changes.")
        else:
            print()
            print("  Please add the configuration manually.")
    else:
        print()
        print("  Configuration not written. Add it manually to your config file.")

    print()


async def main():
    """Main entry point for consolidated server."""
    parser = create_parser()
    args = parser.parse_args()

    # Handle setup wizard
    if args.setup:
        interactive_setup()
        return

    # Parse SSL verify value
    ssl_verify: bool | str | None = None
    if args.ssl_verify:
        ssl_value = args.ssl_verify.lower()
        if ssl_value == "true":
            ssl_verify = True
        elif ssl_value == "false":
            ssl_verify = False
        else:
            # Treat as path to certificate file/directory
            ssl_verify = args.ssl_verify

    server = KimaiMCPServer(
        base_url=args.kimai_url,
        api_token=args.kimai_token,
        default_user_id=args.kimai_user,
        ssl_verify=ssl_verify
    )
    try:
        await server.run()
    finally:
        await server.cleanup()


def entrypoint():
    """Separate non async entrypoint for pyproject.toml script entrypoint."""
    asyncio.run(main())


if __name__ == "__main__":
    entrypoint()

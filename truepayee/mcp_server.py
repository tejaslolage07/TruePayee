"""TruePayee MCP server: three thin tools over api.py. No matching logic lives here.

    python -m truepayee.mcp_server                                  # stdio, for Claude Code
    python -m truepayee.mcp_server --http [--port 8000] [--public-host abc.ngrok-free.app]
                                                                    # streamable HTTP at /mcp/<secret token>

The HTTP endpoint has no login: the secret path is the only guard, and anyone with the URL spends Crustdata credits.
The token lives in state/mcp_token (gitignored) or MCP_PATH_TOKEN. Keep the URL private and stop the tunnel after the demo.
--public-host is the tunnel's hostname; the server only answers requests whose Host header is localhost or that name.
"""
import argparse
import logging
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # also runnable as a plain script

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402

from truepayee import api  # noqa: E402

log = logging.getLogger("truepayee")


def _call(fn, *args):
    """Run an api function; a ValueError is a message for the caller (bad batch id, unknown choice), not a crash."""
    try:
        return fn(*args)
    except ValueError as e:
        raise ToolError(str(e)) from e

server = MCPServer(
    name="TruePayee",
    instructions=(
        "Know-your-payee checks backed by Crustdata company data. Use clean_vendor_list for a vendor CSV, "
        "resolve_review when a person settles a review row, and verify_payee before paying anyone. "
        "Never pay when verify_payee says hold. Show the reasons to the user; they are written for people."),
)


@server.tool(description=(
    "Clean a vendor list. Pass the full CSV text (columns: vendor_name, plus optional email_or_website, city, "
    "annual_spend_inr, row_id). Matches every row to a real company, explains each decision "
    "(auto_match / review / cannot_verify), finds duplicates and rolls up spend per real company in three numbers: "
    "approved for payment, matched but not yet approved, and pending review. "
    "Returns a batch_id to use with resolve_review."))
def clean_vendor_list(csv_text: str) -> dict:
    return _call(api.clean_vendor_list, csv_text)


@server.tool(description=(
    "Check one payee before paying. Returns the company, its Crustdata id, reasons (plus a confidence score when "
    "the answer is hold) and "
    "safe_to_pay: 'yes' only when the payee is confidently matched to a company on the approved vendor list "
    "(approved because the vendor's own domain proved it, or a person approved it) AND the email or website you pass "
    "is on one of that company's domains. A name alone (or a free email address) is always 'hold'. Anything else is "
    "'hold'."))
def verify_payee(name: str, email_or_website: str = "", city: str = "") -> dict:
    return _call(api.verify_payee, name, email_or_website, city)


@server.tool(description=(
    "A person settles one row of a batch. choice: 'approve' (the top suggestion), a crustdata_company_id from the "
    "row's suggestions, 'domain:<domain>' (e.g. domain:example.com) when the right company isn't suggested - the "
    "domain is checked in Crustdata before anything is approved - or 'reject'. Approving adds the company to the "
    "approved vendor list and moves the row's spend to approved for payment. Rows that were auto-matched but not "
    "approved for payment (name or web evidence only) can be approved the same way."))
def resolve_review(batch_id: str, row_id: str, choice: str) -> dict:
    return _call(api.resolve_review, batch_id, row_id, choice)


def path_token() -> str:
    token = os.environ.get("MCP_PATH_TOKEN", "").strip()
    if token:
        return token
    f = api.STATE / "mcp_token"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(secrets.token_urlsafe(24))
        f.chmod(0o600)
    return f.read_text().strip()


def main() -> None:
    ap = argparse.ArgumentParser(description="TruePayee MCP server")
    ap.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--public-host", default=os.environ.get("TRUEPAYEE_PUBLIC_HOST", ""),
                    help="tunnel hostname to accept in the Host header, e.g. abc.ngrok-free.app")
    args = ap.parse_args()
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if not args.http:
        server.run("stdio")
        return
    path = f"/mcp/{path_token()}"
    hosts, origins = ["127.0.0.1:*", "localhost:*"], ["http://127.0.0.1:*", "http://localhost:*"]
    if args.public_host:
        hosts += [args.public_host, f"{args.public_host}:*"]
        origins += [f"https://{args.public_host}"]
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)
    log.info("TruePayee MCP on http://127.0.0.1:%d%s", args.port, path)
    if args.public_host:
        log.info("Custom connector URL: https://%s%s  (keep it private)", args.public_host, path)
    else:
        log.info("No --public-host given: only localhost requests are accepted")
    server.run("streamable-http", host="127.0.0.1", port=args.port, streamable_http_path=path, transport_security=security)


if __name__ == "__main__":
    main()

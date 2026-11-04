#!/usr/bin/env python3
"""Watts Home command-line tool. Uses the integration's API module without Home Assistant.

  python scripts/watts_cli.py login            sign in once and store tokens
  python scripts/watts_cli.py list             show locations, devices, and current readings
  python scripts/watts_cli.py dump             save raw API JSON to captures/ (for fixtures)
  python scripts/watts_cli.py mode DEVICE MODE        e.g. mode 1234 Heat   (changes the device)
  python scripts/watts_cli.py temp DEVICE DEGREES     heat setpoint / hold (changes the device)
  python scripts/watts_cli.py resume DEVICE           cancel hold, back to schedule

Tokens are stored in ~/.config/watts_home/token.json (mode 600).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import subprocess
import sys
import webbrowser
from pathlib import Path

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "watts_home"))

from api import (  # noqa: E402
    TokenManager,
    TokenSet,
    WattsHomeClient,
    build_authorize_url,
    exchange_code,
    extract_code,
    generate_pkce,
)

TOKEN_FILE = Path(os.environ.get("WATTS_TOKEN_FILE", Path.home() / ".config" / "watts_home" / "token.json"))
CAPTURE_DIR = Path(__file__).resolve().parents[1] / "captures"


def save_tokens(tokens: TokenSet) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.touch(mode=0o600, exist_ok=True)
    os.chmod(TOKEN_FILE, 0o600)
    TOKEN_FILE.write_text(json.dumps(tokens.as_dict(), indent=2))


def load_tokens() -> TokenSet:
    if not TOKEN_FILE.exists():
        sys.exit("Not signed in. Run: python scripts/watts_cli.py login")
    return TokenSet.from_dict(json.loads(TOKEN_FILE.read_text()))


PENDING_FILE = TOKEN_FILE.parent / "pending_login.json"


def read_clipboard() -> str:
    """macOS clipboard. Terminal input is capped at 1024 characters and the redirect is ~2000."""
    try:
        return subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def start_login() -> str:
    verifier, challenge = generate_pkce()
    state = secrets.token_urlsafe(16)
    PENDING_FILE.parent.mkdir(parents=True, exist_ok=True)
    PENDING_FILE.touch(mode=0o600, exist_ok=True)
    os.chmod(PENDING_FILE, 0o600)
    PENDING_FILE.write_text(json.dumps({"verifier": verifier, "state": state}))
    url = build_authorize_url(challenge, state)
    print("\nOpening the Watts sign-in page. If it doesn't open, paste this into a browser:\n")
    print(url, "\n")
    webbrowser.open(url)
    return url


async def finish_login(session: aiohttp.ClientSession, pasted: str) -> None:
    if not PENDING_FILE.exists():
        sys.exit("No sign-in in progress. Run: watts_cli.py login")
    pending = json.loads(PENDING_FILE.read_text())
    tokens = await exchange_code(session, extract_code(pasted, pending["state"]), pending["verifier"])
    save_tokens(tokens)
    PENDING_FILE.unlink(missing_ok=True)
    print(f"\nSigned in. Tokens saved to {TOKEN_FILE}")
    await cmd_list(session, None, tokens)


async def cmd_login(session: aiohttp.ClientSession, args) -> None:
    if args.finish is not None:
        # --finish TEXT, or --finish with no text to read the clipboard
        await finish_login(session, args.finish or read_clipboard())
        return
    start_login()
    if args.start:
        print("Sign in, then run:  watts_cli.py login --finish   (reads the clipboard)")
        return
    print("After signing in, the browser tries to open an address starting with")
    print("  msal4b3a6465-94dd-47c2-976c-18bc29c53c2f://auth/?state=…&code=…")
    print("Chrome: DevTools → Console shows it in a \"Failed to launch '…'\" line.")
    print("Safari/Firefox: it's in the address bar or on the error page.\n")
    input("Copy that line or address to the clipboard, then press Return here… ")
    pasted = read_clipboard()
    if "code=" not in pasted:
        sys.exit("The clipboard doesn't contain a code=… address. Copy it and run: watts_cli.py login --finish")
    await finish_login(session, pasted)


def make_client(session: aiohttp.ClientSession, tokens: TokenSet | None = None) -> WattsHomeClient:
    return WattsHomeClient(session, TokenManager(session, tokens or load_tokens(), save_tokens))


async def cmd_list(session: aiohttp.ClientSession, _args, tokens: TokenSet | None = None) -> None:
    client = make_client(session, tokens)
    for loc in await client.get_locations():
        print(f"\nLocation: {loc.name}  [{loc.id}]  away={loc.is_away}")
        for dev in await client.get_location_devices(loc.id):
            unit = f"°{dev.temp_unit}"
            print(f"  • {dev.name}  [{dev.id}]  {dev.model_name}{'  (OFFLINE)' if dev.is_offline else ''}")
            if dev.is_thermostat:
                print(f"      mode={dev.mode} (options {dev.mode_options})  running={dev.operating_state}")
                print(f"      heat={dev.heat_setpoint}{unit} cool={dev.cool_setpoint}{unit}  "
                      f"schedule={'on' if dev.schedule_enabled else 'off'} hold={dev.hold_active}")
            for key in dev.available_sensors:
                print(f"      {key}: {dev.sensor_value(key)}{unit}")
            if dev.humidity is not None:
                print(f"      humidity: {dev.humidity}%")


async def cmd_dump(session: aiohttp.ClientSession, _args) -> None:
    client = make_client(session)
    CAPTURE_DIR.mkdir(exist_ok=True)
    locations = await client.request("GET", "Location", envelope=False)
    (CAPTURE_DIR / "locations.json").write_text(json.dumps(locations, indent=2))
    for loc in await client.get_locations():
        devices = await client.request("GET", "Location", loc.id, "Devices", envelope=False)
        (CAPTURE_DIR / f"devices_{loc.id}.json").write_text(json.dumps(devices, indent=2))
    print(f"Raw responses saved in {CAPTURE_DIR}/ (contain your personal data; don't share them unredacted)")


async def _find_device(client: WattsHomeClient, device_id: str):
    return await client.get_device(device_id)


async def cmd_mode(session, args) -> None:
    client = make_client(session)
    dev = await _find_device(client, args.device)
    if dev.mode_options and args.mode not in dev.mode_options:
        sys.exit(f"{args.mode!r} is not one of {dev.mode_options}")
    await client.set_mode(dev.id, args.mode)
    print("Sent. New state:")
    await cmd_list(session, None)


async def cmd_temp(session, args) -> None:
    client = make_client(session)
    dev = await _find_device(client, args.device)
    if (dev.mode or "").lower() == "cool":
        await client.set_temperature(dev, cool=args.degrees)
    else:
        await client.set_temperature(dev, heat=args.degrees)
    print("Sent. New state:")
    await cmd_list(session, None)


async def cmd_resume(session, args) -> None:
    client = make_client(session)
    await client.cancel_hold(await _find_device(client, args.device))
    print("Sent. New state:")
    await cmd_list(session, None)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("login")
    p.add_argument("--start", action="store_true", help="open the sign-in page and exit")
    p.add_argument("--finish", nargs="?", const="", default=None, metavar="TEXT",
                   help="finish a started sign-in from TEXT, or from the clipboard if omitted")
    sub.add_parser("list")
    sub.add_parser("dump")
    p = sub.add_parser("mode")
    p.add_argument("device")
    p.add_argument("mode")
    p = sub.add_parser("temp")
    p.add_argument("device")
    p.add_argument("degrees", type=float)
    p = sub.add_parser("resume")
    p.add_argument("device")
    # Tolerate punctuation copied along with a command, e.g. "dump."
    argv = sys.argv[1:]
    if argv:
        argv[0] = argv[0].strip(".,;:")
    args = parser.parse_args(argv)
    handler = {"login": cmd_login, "list": cmd_list, "dump": cmd_dump,
               "mode": cmd_mode, "temp": cmd_temp, "resume": cmd_resume}[args.cmd]
    async with aiohttp.ClientSession() as session:
        await handler(session, args)


if __name__ == "__main__":
    asyncio.run(main())

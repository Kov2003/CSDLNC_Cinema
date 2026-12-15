"""Create .env from .env.example, generating every empty password and secret.

Only the Python standard library is needed, so any of the four machines can run it:

    python scripts/init_env.py --m1 100.x.x.x --m2 100.x.x.x \
        --m1-wsl 100.x.x.x --m3-wsl 100.x.x.x --m4-wsl 100.x.x.x
"""

import argparse
import ipaddress
from pathlib import Path
import re
import secrets


ROOT = Path(__file__).resolve().parent.parent
TAILNET = ipaddress.ip_network("100.64.0.0/10")
ADDRESSES = {
    "m1": "M1_IP",
    "m2": "M2_IP",
    "m1_wsl": "M1_WSL_IP",
    "m3_wsl": "M3_WSL_IP",
    "m4_wsl": "M4_WSL_IP",
}


def tailscale_ip(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{value} is not an IPv4 address") from error
    if address not in TAILNET:
        raise argparse.ArgumentTypeError(f"{value} is not a Tailscale address (100.64.0.0/10)")
    return str(address)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, default=ROOT / ".env")
    parser.add_argument("--force", action="store_true", help="overwrite an existing output file")
    for option, name in ADDRESSES.items():
        parser.add_argument(f"--{option.replace('_', '-')}", dest=option, type=tailscale_ip, help=name)
    args = parser.parse_args()

    if args.output.exists() and not args.force:
        parser.exit(1, f"{args.output} already exists. Rename it or pass --force.\n")

    addresses = {name: getattr(args, option) for option, name in ADDRESSES.items()}
    lines = []
    generated = 0
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([A-Z0-9_]+)=(.*)", line)
        if match and not match[2]:
            name = match[1]
            if name.endswith(("_PASSWORD", "_SECRET")):
                # token_urlsafe only uses letters, digits, "_" and "-", as Redis ACL requires.
                line = f"{name}={secrets.token_urlsafe(32)}"
                generated += 1
            elif addresses.get(name):
                line = f"{name}={addresses[name]}"
        lines.append(line)

    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    missing = [name for name, value in addresses.items() if not value]
    print(f"Wrote {args.output} with {generated} generated secrets.")
    if missing:
        print("Still fill in: " + ", ".join(missing))


if __name__ == "__main__":
    main()

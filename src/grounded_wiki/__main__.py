"""Command line entry point.

Only the version flag and argument plumbing exist at M0. The server, ZIM
service, and retrieval pipeline land in M1 onward.
"""

from __future__ import annotations

import argparse
import sys

from grounded_wiki import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grounded-wiki",
        description="Grounded, citation-only Q&A over an offline Wikipedia ZIM.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--zim", metavar="PATH", help="path to the ZIM archive")
    parser.add_argument("--cache-dir", metavar="PATH", help="directory for the unit cache")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="bind port (default: 8080)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.zim:
        print("error: --zim is required (server support lands in M1)", file=sys.stderr)
        return 2
    print(f"grounded-wiki {__version__}: archive={args.zim} host={args.host}:{args.port}")
    print("server not implemented yet (see docs/linux-web-phase1.md, M1)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

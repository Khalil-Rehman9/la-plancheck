"""``python -m lapc_extract <synth|benchmark> ...`` dispatcher.

The sub-modules are also runnable directly (``python -m lapc_extract.synth``,
``python -m lapc_extract.benchmark``); this entry point only forwards the remaining arguments.
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    """Forward to :func:`lapc_extract.synth.main` or :func:`lapc_extract.benchmark.main`."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help"}:
        print("usage: python -m lapc_extract {synth,benchmark} [options]", file=sys.stderr)
        return 0 if args else 2
    command, rest = args[0], args[1:]
    if command == "synth":
        from .synth import main as synth_main

        return synth_main(rest)
    if command == "benchmark":
        from .benchmark import main as benchmark_main

        return benchmark_main(rest)
    print(f"unknown command {command!r}; expected 'synth' or 'benchmark'", file=sys.stderr)
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

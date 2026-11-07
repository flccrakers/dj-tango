"""PyInstaller entry point (absolute import of the package)."""
import os
import sys

# Windowed (console=False) builds on Windows have no stdio; uvicorn's logging calls
# sys.stdout.isatty() and would crash. Give them a null sink.
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))

from dj_tango.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()

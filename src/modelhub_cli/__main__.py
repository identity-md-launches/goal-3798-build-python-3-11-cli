"""Allow ``python -m modelhub_cli`` to use the console dispatcher."""

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())

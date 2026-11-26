"""Allow ``python -m desl`` as an alias of the console script."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())

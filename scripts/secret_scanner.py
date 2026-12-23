"""CLI wrapper for secret scanner."""

from __future__ import annotations

import sys
from architect_framework.infrastructure.security.secret_scanner import (
    main,
)

if __name__ == "__main__":
    sys.exit(main())

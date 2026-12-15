"""`python -m dwm` starts the application; `python -m dwm file.dwm` opens a network."""
import sys

from .app import main

sys.exit(main())

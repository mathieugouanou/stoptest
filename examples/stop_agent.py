"""An example of a stop command that works on Windows, macOS and Linux: it leaves a note that the agent reads."""
from pathlib import Path

Path("STOP").touch()

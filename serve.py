"""Start the Ollama server with a context window large enough for every screen."""
import argparse
import os
import shutil
import socket
import subprocess
import sys

from vce.models import MIN_CONTEXT as CONTEXT_LENGTH

PORT = 11434


def running(port: int = PORT) -> bool:
    with socket.socket() as client:
        client.settimeout(1)
        return client.connect_ex(("127.0.0.1", port)) == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context-length", type=int, default=CONTEXT_LENGTH, help="default: %(default)s")
    args = parser.parse_args(argv)
    if running():
        sys.exit("Ollama is already running, possibly with a smaller window. "
                 "Quit the Ollama app (or stop the other `ollama serve`), then run this again.")
    if not shutil.which("ollama"):
        sys.exit("ollama was not found. Install it from ollama.com")
    try:
        return subprocess.call(["ollama", "serve"], env=os.environ | {"OLLAMA_CONTEXT_LENGTH": str(args.context_length)})
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())

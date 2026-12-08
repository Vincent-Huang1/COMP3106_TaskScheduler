# Starts the interactive demonstration GUI.
#
#   python3 demo.py                 opens http://127.0.0.1:8765 in the browser
#   python3 demo.py --port 9000     another port
#   python3 demo.py --no-browser    just start the server
#
# Standard library only; no install step is needed.

import argparse
import errno
import os
import threading
import webbrowser

from gui import api
from gui.server import create_server


def main():
    parser = argparse.ArgumentParser(description="Run the scheduling demo GUI locally.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--verbose", action="store_true", help="log every request")
    parser.add_argument("--results-root", default=None,
                        help="folder holding results/ and results_*/ (default: this repository)")
    args = parser.parse_args()

    if args.results_root:
        api.RESULTS_ROOT = os.path.abspath(args.results_root)

    server = None

    # If the port is taken (e.g. an earlier demo is still open), try the next few
    for port in range(args.port, args.port + 10):
        try:
            server = create_server(port, args.verbose)
            break
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise

    if server is None:
        raise SystemExit(f"ports {args.port} to {args.port + 9} are all in use")

    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Scheduling demo running at {url}  (Ctrl+C to stop)")

    if not args.no_browser:
        threading.Timer(0.4, webbrowser.open, [url]).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

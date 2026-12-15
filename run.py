"""One command to start the demo: python run.py

Checks the data, starts the mock GREATER API on :8787 if it isn't already running,
then serves the QWELL Ops Desk on http://127.0.0.1:8790. Ctrl+C stops both.
"""
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "app"))


def mock_up():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8787/health", timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def main():
    child = None
    if not mock_up():
        print("Checking the data (tools/check_data.py)...")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "check_data.py")],
                           stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        if r.returncode != 0:
            sys.exit("check_data.py failed: run it by itself to see why.")
        print("Starting the mock GREATER API on http://127.0.0.1:8787 ...")
        child = subprocess.Popen([sys.executable, os.path.join(ROOT, "mock-api", "server.py")],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        for _ in range(50):
            if mock_up():
                break
            time.sleep(0.2)
        else:
            sys.exit("The mock API didn't start. Is port 8787 in use?")
    else:
        print("Mock GREATER API already running on :8787.")
    import app  # noqa: E402
    import volunteers  # noqa: E402,F401  (registers steps 3 and 4)
    if "--no-browser" not in sys.argv:
        try:
            webbrowser.open("http://127.0.0.1:8790")
        except Exception:
            pass
    try:
        app.serve()
    except KeyboardInterrupt:
        pass
    finally:
        if child:
            child.terminate()


if __name__ == "__main__":
    main()

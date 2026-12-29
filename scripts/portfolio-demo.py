"""Run LFLLME locally with fictional data and no model credentials."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser


HOST = "127.0.0.1"
PORTS = (18120, 15120)
OPENER = build_opener(ProxyHandler({}))
PLATFORM_ENV = {
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR",
    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "LANG", "LD_LIBRARY_PATH",
}


def request(url, data=None, timeout=5):
    headers = {"Content-Type": "application/json"} if data is not None else {}
    body = json.dumps(data).encode("utf-8") if data is not None else None
    with OPENER.open(Request(url, data=body, headers=headers), timeout=timeout) as response:
        if response.headers.get_content_type() == "application/json":
            return json.load(response)
        return response.read().decode("utf-8")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def wait_for(process, url):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        require(process.poll() is None, f"Demo service exited before serving {url}. See its output above.")
        try:
            return request(url, timeout=1)
        except (URLError, TimeoutError):
            time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {url}.")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def clean_up(directory):
    # Windows can briefly retain SQLite handles after the backend has exited.
    for attempt in range(6):
        try:
            directory.cleanup()
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.25)


def start(stack, command, folder, env):
    process = subprocess.Popen(command, cwd=folder, env=env)
    stack.callback(stop, process)
    return process


def run_demo(repo, check, open_browser):
    ports = PORTS
    with ExitStack() as stack:
        # Refuse to reuse a live app or model service.
        with ExitStack() as probes:
            for port in ports:
                probe = probes.enter_context(socket.socket())
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                try:
                    probe.bind((HOST, port))
                except OSError as error:
                    raise RuntimeError(f"Demo port {port} is unavailable. Leave its current owner running.") from error

        directory = TemporaryDirectory(prefix="lfllme-portfolio-")
        stack.callback(clean_up, directory)
        temp = Path(directory.name)
        api_port, web_port = ports[:2]
        api, web = (f"http://{HOST}:{port}" for port in (api_port, web_port))
        front = repo / "frontend"
        vite = front / "node_modules" / "vite" / "bin" / "vite.js"
        node = shutil.which("node")
        require(node and vite.is_file(), f"Install Node.js and run npm ci in {front}.")
        env = {key: value for key, value in os.environ.items() if key.upper() in PLATFORM_ENV}
        env.update(PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        python = [sys.executable, "-B"]

        backend = repo / "backend"
        seed = backend / "scripts" / "seed.py"
        env.update(
            PYTHONPATH=str(backend), DATABASE_URL=f"sqlite+pysqlite:///{(temp / 'demo.db').as_posix()}",
            ENV="development", LLM_DEFAULT_PROVIDER="mock", RESEARCH_PROVIDER="mock",
            CORS_ORIGINS=web, VITE_API_URL=api,
        )
        backend_dir = temp  # Settings looks for .env in the current directory.

        require(seed.is_file(), f"Demo seed not found in {repo}.")
        subprocess.run([*python, str(seed)], cwd=backend_dir, env=env, check=True, timeout=60)
        backend_process = start(stack, [*python, "-m", "uvicorn", "app.main:app",
                                       "--host", HOST, "--port", str(api_port)], backend_dir, env)
        health = wait_for(backend_process, api + "/health")
        frontend = start(stack, [node, str(vite), "--host", HOST, "--port", str(web_port),
                                 "--strictPort"], front, env)
        wait_for(frontend, web)
        require(health.get("actual_provider") == "mock", "Expected scripted LFLLME provider.")
        projects = request(api + "/projects")
        require(len(projects) == 1 and projects[0]["name"] == "Demo Novel", "Unexpected demo data.")
        project_id = projects[0]["id"]
        facts = request(f"{api}/facts?project_id={project_id}")
        require(any(fact["key"] == "age" and fact["is_locked"] for fact in facts), "Missing locked canon.")
        if check:
            run = request(api + "/generate", {
                "project_id": project_id, "task": "Continue the scene about the letter."
            }, timeout=30)
            require(run.get("run_id"), "Generation did not create a reviewable run.")
            require(facts == request(f"{api}/facts?project_id={project_id}"),
                    "A generation request changed canon before review.")
        print(f"LFLLME demo: {web}/ (select Demo Novel)", flush=True)

        if check:
            print("Demo checks passed. Stopping local services.", flush=True)
            return
        if open_browser:
            webbrowser.open(web)
        print("Press Ctrl+C to stop the demo and discard its temporary sample data.", flush=True)
        while frontend.poll() is None and backend_process.poll() is None:
            time.sleep(0.5)
        raise RuntimeError("A demo process stopped. See the output above.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Run the sample workflow and stop")
    parser.add_argument("--open", action="store_true", help="Open the browser when the demo is ready")
    args = parser.parse_args()
    try:
        run_demo(Path(__file__).resolve().parents[1], args.check, args.open)
    except KeyboardInterrupt:
        print("\nDemo stopped.")
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Demo failed: {error}\n")


if __name__ == "__main__":
    main()

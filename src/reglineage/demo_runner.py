"""Safe one-command orchestration for the recorded North-Star demo."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

import uvicorn

from reglineage.agent.web import create_app
from reglineage.composition import TaxiSlice
from reglineage.north_star_console import NorthStarConsole
from reglineage.rehearsal import run_rehearsal
from reglineage.replay import CacheProvisionError, provision_cache


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve(strict=False).relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def _validate_empty_work(path: Path) -> None:
    if path.is_symlink():
        raise RuntimeError("Demo work directory must not be a symbolic link")
    if path.exists() and (not path.is_dir() or next(path.iterdir(), None) is not None):
        raise RuntimeError(
            f"Refusing nonempty or non-directory demo work path: {path}"
        )


def _validate_paths(cache: Path, work: Path, evidence: Path) -> None:
    _validate_empty_work(work)
    cache_path = cache.resolve(strict=False)
    work_path = work.resolve(strict=False)
    evidence_path = evidence.resolve(strict=False)
    if (
        cache_path == work_path
        or cache_path.is_relative_to(work_path)
        or work_path.is_relative_to(cache_path)
    ):
        raise RuntimeError("Demo cache and work directories must not overlap")
    if evidence_path == work_path or not evidence_path.is_relative_to(work_path):
        raise RuntimeError("Demo evidence path must be inside the work directory")


def _create_empty_work(path: Path) -> None:
    try:
        path.mkdir(parents=True)
    except FileExistsError:
        pass
    _validate_empty_work(path)


def _stop_server(server: uvicorn.Server, thread: threading.Thread) -> None:
    interrupted = False
    server.should_exit = True
    try:
        thread.join(10)
    except KeyboardInterrupt:
        interrupted = True
    if thread.is_alive():
        server.force_exit = True
        deadline = time.monotonic() + 2
        while thread.is_alive() and time.monotonic() < deadline:
            try:
                thread.join(0.1)
            except KeyboardInterrupt:
                interrupted = True
    if thread.is_alive():
        raise RuntimeError("Evidence Console server did not stop")
    if interrupted:
        raise KeyboardInterrupt


@contextmanager
def _console_server(
    service: TaxiSlice, host: str, port: int
) -> Iterator[None]:
    app = create_app(console=NorthStarConsole(service, owns_service=False))
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=host,
            port=port,
            log_level="warning",
            access_log=False,
        )
    )
    failures: list[BaseException] = []

    def serve() -> None:
        try:
            server.run()
        except BaseException as exc:
            failures.append(exc)

    thread = threading.Thread(target=serve, name="reglineage-demo-console")
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            if failures or not thread.is_alive():
                raise RuntimeError("Evidence Console server failed to start") from (
                    failures[0] if failures else None
                )
            if time.monotonic() >= deadline:
                raise RuntimeError("Evidence Console server startup timed out")
            time.sleep(0.01)
        yield
        if failures or not thread.is_alive():
            raise RuntimeError("Evidence Console server stopped unexpectedly") from (
                failures[0] if failures else None
            )
    finally:
        _stop_server(server, thread)


def _completed_evidence(path: Path, *, interrupted: bool) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Completed demo evidence was not persisted") from exc
    steps = value.get("steps") if isinstance(value, dict) else None
    restoration = value.get("restoration") if isinstance(value, dict) else None
    if not (
        isinstance(value, dict)
        and value.get("status") == "PASS"
        and isinstance(steps, list)
        and all(isinstance(item, dict) for item in steps)
        and [item.get("step") for item in steps] == list(range(1, 23))
        and isinstance(restoration, dict)
        and restoration.get("receipt_hash")
    ):
        raise RuntimeError("Demo evidence is incomplete or lacks verified restoration")
    if interrupted and value.get("capture_interrupted") is not True:
        raise RuntimeError("Interrupted demo evidence lacks its interruption marker")
    return value


def run_demo(
    *,
    cache_dir: Path | str,
    work_dir: Path | str,
    evidence_path: Path | str,
    host: str = "127.0.0.1",
    port: int = 8000,
    offline: bool = False,
    prepare_only: bool = False,
    step_observer: Callable[[Mapping[str, object]], None] | None = None,
) -> int:
    """Provision, rehearse, pause on the live service, restore, and exit."""

    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("The unauthenticated demo console must bind to loopback")
    if isinstance(port, bool) or not 1 <= port <= 65535:
        raise ValueError("Demo console port must be between 1 and 65535")

    cache = Path(cache_dir)
    work = Path(work_dir)
    evidence = Path(evidence_path)
    if not prepare_only:
        _validate_paths(cache, work, evidence)
    try:
        cache_info = provision_cache(cache, offline=offline)
    except CacheProvisionError as exc:
        if offline:
            raise RuntimeError(f"Offline demo cache is unavailable: {exc}") from exc
        raise

    cache_mode = (
        "NETWORK_FETCHED_AND_VERIFIED"
        if cache_info["network_used"]
        else "OFFLINE_VERIFIED"
        if offline
        else "LOCAL_CACHE_VERIFIED"
    )
    print(
        f"Cache {cache_mode} · exact bytes and SHA-256 verified · "
        f"{int(cache_info['source_rows']):,} HISTORICAL rows",
        flush=True,
    )
    if prepare_only:
        print(f"Prepared cache: {_display_path(cache)}", flush=True)
        return 0

    _create_empty_work(work)
    callback_invoked = False
    capture_interrupted = False
    url_host = f"[{host}]" if ":" in host else host
    url = f"http://{url_host}:{port}/?demo=1"

    def before_restore(
        service: TaxiSlice, completed_steps: tuple[dict[str, object], ...]
    ) -> None:
        nonlocal callback_invoked, capture_interrupted
        if callback_invoked:
            raise RuntimeError("Demo capture callback ran more than once")
        if tuple(item.get("step") for item in completed_steps) != tuple(range(1, 23)):
            raise RuntimeError("Demo console requires all 22 completed rehearsal steps")
        callback_invoked = True
        try:
            with _console_server(service, host, port):
                print(f"Console: {url}", flush=True)
                print(f"Work directory: {_display_path(work)}", flush=True)
                print(
                    f"Evidence after restoration: {_display_path(evidence)}",
                    flush=True,
                )
                print(
                    "Ctrl-C stops the console, restores governance, saves evidence, "
                    "and exits 130.",
                    flush=True,
                )
                input("Console ready for capture · press Enter to restore and exit: ")
        except KeyboardInterrupt:
            capture_interrupted = True
            print("\nConsole stopped · restoring exact governance...", flush=True)
            raise
        print("Console stopped · restoring exact governance...", flush=True)

    try:
        run_rehearsal(
            cache_dir=cache,
            work_dir=work,
            evidence_path=evidence,
            step_observer=step_observer,
            before_restore=before_restore,
        )
    except KeyboardInterrupt as exc:
        if not capture_interrupted:
            raise
        try:
            completed = _completed_evidence(evidence, interrupted=True)
        except RuntimeError as cleanup_error:
            raise cleanup_error from exc
        print(
            "Governance restored · evidence saved · "
            f"receipt {completed['restoration']['receipt_hash']}",
            flush=True,
        )
        return 130

    if not callback_invoked:
        raise RuntimeError("Canonical rehearsal did not invoke the demo capture callback")
    completed = _completed_evidence(evidence, interrupted=capture_interrupted)
    print(
        "Governance restored · evidence saved · "
        f"receipt {completed['restoration']['receipt_hash']}",
        flush=True,
    )
    return 130 if capture_interrupted else 0

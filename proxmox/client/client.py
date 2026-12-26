"""HTTP client for the Proxmox VE REST API."""

from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from proxmox.client.auth import AuthManager
from proxmox.client.exceptions import AuthError, ProxmoxAPIError, ProxmoxError
from proxmox.utils.helpers import attach_node
from proxmox.utils.logging import log_error
from proxmox.utils.redact import redact_body, redact_headers


def _log_line(entry: dict) -> str:
    """Format a log entry dict as a single text line."""
    ts = entry.get("time", "")
    if isinstance(ts, (int, float)):
        try:
            ts = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        except (OSError, ValueError):
            ts = str(ts)
    elif not isinstance(ts, str):
        ts = str(ts)

    parts = [ts]
    tag = entry.get("tag", "")
    node = entry.get("node", "")
    if tag:
        parts.append(f"[{tag}]")
    if node:
        parts.append(f"[{node}]")
    msg = entry.get("msg", "")
    parts.append(msg)
    return " ".join(parts)


def _task_warnings(exitstatus: str) -> int | None:
    """Return N for ``WARNINGS: N``, the status of a task that did finish."""
    match = re.fullmatch(r"WARNINGS: (\d+)", exitstatus)
    return int(match.group(1)) if match else None


class ProxmoxClient:
    """Wraps httpx to talk to the Proxmox VE JSON API.

    Handles:
    - Base URL construction (prefixes /api2/json)
    - Auth header injection
    - Timeout control
    - TLS verification toggle
    - Retry on 5xx with exponential backoff
    - Dry-run mode
    - CSRF ticket auto-refresh on 401
    """

    def __init__(
        self,
        base_url: str,
        auth_manager: AuthManager,
        *,
        timeout: int = 30,
        verify_tls: bool = True,
        dry_run: bool = False,
        retries: int = 3,
        verbose: bool = False,
    ):
        # Normalise trailing slash
        self._base_url = base_url.rstrip("/")
        self._auth = auth_manager
        self._timeout = timeout
        self._verify_tls = verify_tls
        self._dry_run = dry_run
        self._max_retries = retries
        self._verbose = verbose
        self._username: str | None = None
        self._password: str | None = None
        # Set when a dry-run answered a request with empty data, so a handler's
        # "not found" says nothing about the real cluster.
        self.dry_run_simulated = False
        # Nodes that could not be queried while listing across the cluster.
        self.failed_nodes: list[str] = []

    @property
    def dry_run(self) -> bool:
        """True if requests are printed, not sent."""
        return self._dry_run

    # ------------------------------------------------------------------
    # Public HTTP methods
    # ------------------------------------------------------------------

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        content: str | None = None,
    ) -> dict[str, Any] | list[Any]:
        """Send an HTTP request and unwrap the Proxmox JSON envelope.

        Returns ``response.json()["data"]`` on success.

        Set ``content`` to send a raw string body (e.g. pre-encoded form data)
        instead of ``data`` which gets form-encoded by httpx.
        """
        path = self._normalise_path(path)
        full_url = f"{self._base_url}/api2/json{path}"

        self._debug(f"{method} {full_url}")
        if content:
            self._debug(f"  content: {redact_body(content)[:200]}")
        elif data:
            self._debug(f"  body: {redact_body(data)}")

        if self._dry_run:
            self._print_dry_run(method, full_url, data or {"content": content})
            return {}

        return self._send_with_retry(method, full_url, params, data, content)

    def get(self, path: str, *, params: dict[str, Any] | None = None) -> dict[str, Any] | list[Any]:
        return self.request("GET", path, params=params)

    def post(
        self, path: str, *, data: dict[str, Any] | None = None
    ) -> dict[str, Any] | list[Any]:
        return self.request("POST", path, data=data)

    def put(
        self, path: str, *, data: dict[str, Any] | None = None
    ) -> dict[str, Any] | list[Any]:
        return self.request("PUT", path, data=data)

    def delete(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> dict[str, Any] | list[Any]:
        return self.request("DELETE", path, params=params)

    def upload(
        self,
        node: str,
        storage: str,
        file_path: str,
        *,
        content_type: str = "iso",
    ) -> dict[str, Any]:
        """Upload a file to a storage via multipart/form-data.

        Args:
            node: Target node name.
            storage: Storage ID (e.g. 'local').
            file_path: Path to the local file to upload.
            content_type: Proxmox content type ('iso', 'vztmpl', 'import').
        """
        path = f"/nodes/{node}/storage/{storage}/upload"
        full_url = f"{self._base_url}/api2/json{path}"

        if self._dry_run:
            self._print_dry_run("POST", full_url, None)
            print(f"File: {file_path} (content={content_type})")
            return {}

        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        filename = os.path.basename(file_path)
        file_size = os.path.getsize(file_path)

        self._debug(f"POST {full_url}")
        self._debug(f"  file: {file_path} ({file_size} bytes)")

        headers = self._auth.get_headers()

        with open(file_path, "rb") as f:
            try:
                resp = httpx.post(
                    full_url,
                    files={"filename": (filename, f, "application/octet-stream")},
                    data={"content": content_type},
                    headers=headers,
                    timeout=self._timeout,
                    verify=self._verify_tls,
                )
            except httpx.RequestError as exc:
                msg = str(exc)
                if "SSL" in msg or "certificate" in msg.lower():
                    msg += "\nHint: use --insecure to skip TLS verification"
                raise ProxmoxAPIError(0, {"message": msg}, full_url) from exc

        self._debug(f"  ← {resp.status_code}")

        if not (200 <= resp.status_code < 300):
            try:
                body = resp.json()
            except Exception:
                body = {"message": resp.text}
            raise ProxmoxAPIError(resp.status_code, body, full_url)

        envelope = resp.json()
        return envelope.get("data", envelope)

    def set_credentials(self, username: str, password: str) -> None:
        """Store credentials for lazy / auto-refresh authentication."""
        self._username = username
        self._password = password

    def change_password(self, userid: str, password: str) -> dict[str, Any] | list[Any]:
        """Set the password of a user. Proxmox refuses this with an API token."""
        data = {"userid": userid, "password": password}
        # Everybody but root@pam must confirm with their own login password
        if self._password and self._username != "root@pam":
            data["confirmation-password"] = self._password
        return self.put("/access/password", data=data)

    def authenticate(self) -> None:
        """Explicitly authenticate the client (password method)."""
        if self._username and self._password:
            self._auth.authenticate_password(
                self._base_url, self._username, self._password, verify=self._verify_tls
            )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _normalise_path(path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        return path

    def _send_with_retry(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None,
        data: dict[str, Any] | None,
        content: str | None = None,
    ) -> dict[str, Any] | list[Any]:
        last_exc: Exception | None = None

        for attempt in range(self._max_retries + 1):
            try:
                return self._send_one(method, url, params, data, content)
            except AuthError:
                raise  # don't retry auth errors
            except ProxmoxAPIError as exc:
                if exc.status_code < 500:
                    raise
                last_exc = exc
                if attempt < self._max_retries:
                    delay = 2**attempt
                    self._debug(f"  ⏳ retry {attempt + 1}/{self._max_retries} in {delay}s ...")
                    time.sleep(delay)
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    delay = 2**attempt
                    self._debug(f"  ⏳ timeout, retry {attempt + 1}/{self._max_retries} in {delay}s ...")
                    time.sleep(delay)

        if isinstance(last_exc, ProxmoxAPIError):
            raise last_exc
        raise ProxmoxAPIError(0, {"message": str(last_exc)}, url)

    def _send_one(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None,
        data: dict[str, Any] | None,
        content: str | None = None,
    ) -> dict[str, Any] | list[Any]:
        headers = self._auth.get_headers()

        # Build the httpx kwargs
        httpx_kwargs: dict[str, Any] = dict(
            method=method,
            url=url,
            params=params,
            headers=headers,
            timeout=self._timeout,
            verify=self._verify_tls,
        )
        if content is not None:
            httpx_kwargs["content"] = content
            httpx_kwargs["headers"] = {**headers, "Content-Type": "application/x-www-form-urlencoded"}
        else:
            httpx_kwargs["data"] = data

        try:
            resp = httpx.request(**httpx_kwargs)
        except httpx.TimeoutException:
            raise
        except httpx.RequestError as exc:
            # Wrap connection / TLS errors
            msg = str(exc)
            if "SSL" in msg or "certificate" in msg.lower():
                msg += "\nHint: use --insecure to skip TLS verification"
            raise ProxmoxAPIError(0, {"message": msg}, url) from exc

        self._debug(f"  ← {resp.status_code}")

        if resp.status_code == 401 and self._username and self._password:
            # Auto-refresh ticket once
            self._debug("  🔄 re-authenticating ...")
            self.authenticate()
            retry_headers = self._auth.get_headers()
            retry_kwargs = dict(httpx_kwargs)
            retry_kwargs["headers"] = retry_headers
            resp = httpx.request(**retry_kwargs)

        if not (200 <= resp.status_code < 300):
            try:
                body = resp.json()
            except Exception:
                body = {"message": resp.text}
            # Some errors carry their message only in the HTTP reason phrase
            if isinstance(body, dict) and not body.get("message") and not body.get("errors"):
                body["message"] = resp.reason_phrase
            raise ProxmoxAPIError(resp.status_code, body, url)

        # Unwrap Proxmox JSON envelope
        envelope = resp.json()
        return envelope.get("data", envelope)

    def _print_dry_run(self, method: str, url: str, data: dict[str, Any] | None) -> None:
        self.dry_run_simulated = True
        print(f"{method} {url}")
        print(f"Headers: {redact_headers(self._auth.get_headers())}")
        if data:
            print(f"Body: {redact_body(data)}")

    def record_node_failure(self, node: str, exc: Exception) -> None:
        """Warn that *node* could not be queried, so the output is incomplete.

        ``main()`` ends with a non-zero exit code when any node was recorded.
        """
        if node in self.failed_nodes:
            return
        self.failed_nodes.append(node)
        log_error(f"node '{node}' could not be queried, the list is incomplete: {exc}")

    def _debug(self, message: str) -> None:
        if self._verbose:
            import sys

            print(f"[proxmox] {message}", file=sys.stderr)

    # ------------------------------------------------------------------
    # Task log streaming
    # ------------------------------------------------------------------

    def wait_for_task(
        self,
        upid: str,
        *,
        timeout_s: float = 600.0,
        poll_s: float = 0.5,
    ) -> dict[str, Any]:
        """Block until a Proxmox task reaches a terminal state.

        Polls ``GET /nodes/{node}/tasks/{upid}/status`` until the task is
        ``stopped`` (returning ``ok``/``error``) or ``timeout_s`` elapses.
        A task that finished with warnings is ``ok``, with a ``warnings`` count.

        In ``--dry-run`` mode it performs a single status probe (so the GET is
        printed) and returns a synthetic ``ok`` result without looping.
        """
        import time

        node = self._extract_node_from_upid(upid)
        if not node:
            return {"error": f"Could not extract node from UPID: {upid}", "upid": upid}

        if self._dry_run:
            self.get(f"/nodes/{node}/tasks/{upid}/status")
            return {
                "data": {"status": "stopped", "exitstatus": "OK"},
                "result": "ok",
                "upid": upid,
                "dry_run": True,
            }

        started = time.monotonic()
        while True:
            status = self.get(f"/nodes/{node}/tasks/{upid}/status")
            if not isinstance(status, dict):
                return {"error": "Failed to read task status", "detail": status, "upid": upid}

            if status.get("status") == "stopped":
                exitstatus = status.get("exitstatus", "")
                attach_node(status, node)
                status["elapsed_ms"] = int((time.monotonic() - started) * 1000)
                if exitstatus == "OK":
                    return {"data": status, "result": "ok", "upid": upid}
                warnings = _task_warnings(str(exitstatus))
                if warnings is not None:
                    return {
                        "data": status,
                        "result": "ok",
                        "warnings": warnings,
                        "exitstatus": exitstatus,
                        "upid": upid,
                    }
                return {
                    "data": status,
                    "result": "error",
                    "exitstatus": exitstatus,
                    "upid": upid,
                }

            if time.monotonic() - started >= timeout_s:
                return {
                    "error": f"Task did not complete within {timeout_s}s",
                    "current_status": status.get("status"),
                    "upid": upid,
                }

            time.sleep(poll_s)

    def stream_task_log(self, upid: str, *, follow: bool = False) -> None:
        """Print all the log lines of a task to stdout.

        With ``follow``, keep polling until the task ends.

        Raises:
            ProxmoxError: if the log cannot be read or, with ``follow``, if the
                task failed.
        """
        node = self._extract_node_from_upid(upid)
        if not node:
            raise ProxmoxError(f"Could not extract node from UPID: {upid}")
        task_path = f"/nodes/{node}/tasks/{upid}"

        if self._dry_run:
            self._print_dry_run("GET", f"{self._base_url}/api2/json{task_path}/log", None)
            if follow:
                print(f"[dry-run] --follow would poll {task_path}/status until stopped")
            return

        if not follow:
            self._print_task_log(task_path, 0)
            return

        printed = 0
        failures = 0
        while True:
            try:
                # Status first: once it is stopped, the log is complete
                status = self.get(f"{task_path}/status")
                stopped = isinstance(status, dict) and status.get("status") == "stopped"
                printed = self._print_task_log(task_path, printed, partial=not stopped)
                failures = 0
            except ProxmoxAPIError as exc:
                failures += 1
                if 400 <= exc.status_code < 500 or failures >= 5:
                    raise
                stopped = False
            if stopped:
                break
            time.sleep(1)

        exitstatus = str(status.get("exitstatus", ""))
        print(f"\nTask completed with exit code: {exitstatus}")
        if exitstatus != "OK" and _task_warnings(exitstatus) is None:
            raise ProxmoxError(f"Task failed: {exitstatus}")

    def _print_task_log(self, task_path: str, start: int, *, partial: bool = False) -> int:
        """Print the log from line *start* on and return the number of lines read."""
        page_size = 500  # the API returns only 50 lines by default
        while True:
            lines = self.get(f"{task_path}/log", params={"start": start, "limit": page_size})
            if not isinstance(lines, list):
                return start
            # Proxmox sends this placeholder while the log is still empty
            if partial and start == 0 and [e.get("t") for e in lines] == ["no content"]:
                return 0
            for entry in lines:
                print(entry.get("t", ""), flush=True)
            start += len(lines)
            if len(lines) < page_size:
                return start

    @staticmethod
    def _extract_node_from_upid(upid: str) -> str | None:
        """Parse node name from a Proxmox UPID string: UPID:{node}:..."""
        parts = upid.split(":")
        if len(parts) >= 2:
            return parts[1]
        return None

    def stream_log(
        self,
        path: str,
        *,
        follow: bool = False,
        params: dict | None = None,
    ) -> None:
        """Stream log entries from a polling endpoint (cluster/log, node/ceph/log).

        Args:
            path: API path to poll (e.g., '/cluster/log').
            follow: If True, keep polling for new entries (Ctrl+C to stop).
            params: Optional query params (e.g., {'max': 100}).
        """
        base_params = dict(params) if params else {}

        if self._dry_run:
            self._print_dry_run("GET", f"{self._base_url}/api2/json{path}", base_params)
            if follow:
                print("[dry-run] --follow would poll until Ctrl+C")
            return

        seen: set[str] = set()

        try:
            while True:
                try:
                    data = self.request("GET", path, params=base_params)
                except ProxmoxAPIError as exc:
                    if not follow or 400 <= exc.status_code < 500:
                        raise
                    time.sleep(1)
                    continue

                if not isinstance(data, list):
                    break

                new_entries = []
                for entry in data:
                    eid = entry.get("id", "")
                    ekey = f"{entry.get('time', '')}:{eid}"
                    if ekey not in seen:
                        seen.add(ekey)
                        new_entries.append(entry)

                # Print new entries oldest-first
                try:
                    for entry in reversed(new_entries):
                        line = _log_line(entry)
                        print(line, flush=True)
                except BrokenPipeError:
                    return

                if not follow:
                    break

                time.sleep(1)
        except KeyboardInterrupt:
            pass

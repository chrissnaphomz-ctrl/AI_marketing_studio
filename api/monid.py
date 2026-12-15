"""Monid client: the paid broker in front of third-party scrapers (Apify first).

Two verbs, and only the second costs money. `POST /v1/inspect` is free and
returns the endpoint's input schema — the same shape `/v1/run` takes — plus its
price and measured latency percentiles, so a payload can be checked against the
contract before anything is spent. `POST /v1/run` is billed: most providers
answer inside the POST, Apify answers 202 with a run id that is polled until it
reaches a terminal status.

Nearly every trap here is a non-2xx status that is not a failure. A COMPLETED
run can arrive under HTTP 404 (the provider found nothing — normal, not
charged) or under HTTP 502 (the provider's own balance refused it — an operator
problem, not a retry). `urllib.request.urlopen` raises for both, so the body is
read off the exception instead of discarded. A run can also be refused by a
workspace budget control with a plain HTTP 200 and `status: "BLOCKED"`. Read
every reply; never trust the status line alone.

Run the module directly for a zero-spend transport check:
    .venv/bin/python -m api.monid
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from . import config

# Compared case-sensitively, exactly as Monid emits them. Anything else
# ("READY", "RUNNING") means the run is still in flight and has to be polled.
TERMINAL = frozenset({"COMPLETED", "FAILED", "BLOCKED", "STOPPED", "TIMED_OUT"})


class MonidError(RuntimeError):
    """Monid answered with an error we should surface to the user."""


class MonidFundsError(MonidError):
    """The wallet or a workspace budget refused the call; nothing ran."""


# --------------------------------------------------------------------------- #
# transport
# --------------------------------------------------------------------------- #

def _key() -> str:
    """The workspace key, as a MonidError when it was never provisioned.

    `config.monid_key()` has already turned the loader's `SystemExit` into a
    `config.MissingKey` (an ordinary exception, so job runners survive it);
    this renames it into this module's own error so a presence failure reads
    like every other Monid failure rather than like a config crash.
    """
    try:
        return config.monid_key()
    except config.MissingKey as exc:
        raise MonidError(
            "MONID_API_KEY is not set — presence cannot be fetched until it is "
            f"provisioned ({exc})."
        ) from None


def _call(method: str, path: str, body: dict | None,
          headers: dict[str, str], timeout: int) -> tuple[int, dict]:
    """One round trip. Returns (http_status, parsed_body), never raises on status.

    Reading `exc.read()` is the whole point of this helper: Monid returns a
    complete run record under 4xx/5xx (a provider 404 arrives as a COMPLETED
    run), and urlopen raises HTTPError before the caller can see it. An
    HTTPError that is dropped takes a paid run's only copy of its output with
    it, and the run then has to be bought again to be read.
    """
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request_headers = {
        "Authorization": f"Bearer {_key()}",
        "Accept": "application/json",
    }
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    request_headers.update(headers)

    request = urllib.request.Request(
        config.monid_base().rstrip("/") + path,
        data=data,
        method=method,
        headers=request_headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        status = exc.code
    except (urllib.error.URLError, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        raise MonidError(f"network error reaching Monid: {reason}") from exc

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return status, {"error": "non-JSON response", "raw": raw[:2000]}
    return status, parsed if isinstance(parsed, dict) else {"raw": parsed}


def _describe(status: int, body: dict) -> str:
    """The error envelope's `message`, verbatim, behind what it was answering.

    `errorCode` is the branch key callers can act on; `message` is the text a
    human reads, and it is never rewritten — Monid's own wording is more
    specific than anything this module could reconstruct.
    """
    tag = body.get("errorCode") or body.get("code")
    label = f"HTTP {status}" + (f" {tag}" if tag else "")
    message = body.get("message")
    if isinstance(message, str) and message:
        return f"Monid {label}: {message}"
    return f"Monid {label}: {json.dumps(body, default=str)[:300]}"


def _provider_http(body: dict) -> int | None:
    """The status the provider itself returned, read out of the run record."""
    response = body.get("providerResponse")
    if isinstance(response, dict):
        value = response.get("httpStatus")
        if isinstance(value, int):
            return value
    return None


def _detail(body: dict) -> str:
    """A short, factual tail for a run that ended without an output."""
    bits: list[str] = []
    provider_http = _provider_http(body)
    if provider_http is not None:
        bits.append(f"provider HTTP {provider_http}")
    output = body.get("output")
    if output not in (None, "", [], {}):
        bits.append(f"output {json.dumps(output, default=str)[:300]}")
    return ", ".join(bits) or "empty run record"


def _check_idempotency_key(key: str) -> None:
    """Reject a key Monid would reject anyway, with a reason instead of a 422.

    The documented constraint is printable ASCII 0x20-0x7E, 1-255 chars. A key
    that fails it means the call is not de-duplicated at all, which is a billing
    hazard rather than a formatting nit.
    """
    if not 1 <= len(key) <= 255 or not all(" " <= char <= "~" for char in key):
        raise MonidError(
            "idempotency_key must be 1-255 printable ASCII characters "
            f"(0x20-0x7E), got {len(key)} chars. A rejected key means the call "
            "is not de-duplicated."
        )


# --------------------------------------------------------------------------- #
# paid call log
# --------------------------------------------------------------------------- #

def _slug(value: str, limit: int = 80) -> str:
    """Filename-safe: an endpoint is a path, and "/" would make a directory."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-")
    return cleaned[:limit].strip("-") or "call"


def _paid_log(provider: str, endpoint: str, phase: str, payload) -> None:
    """Append one JSON record of a paid call: the request, then its output.

    Written because the only way to get a lost reply back is to run the actor
    again at full price, and the superseded client lost exactly that way — it
    dropped the body of a non-2xx reply and had to re-run the call to read it.
    The request lands on disk before the POST is sent, so an operator can always
    reconstruct what was bought. Every failure in here is swallowed: a full disk
    must not fail a call that has already been charged.
    """
    try:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S.%f")
        directory = config.paid_log_dir()
        directory.mkdir(parents=True, exist_ok=True)
        # Only the request phase knows the input; the output file is paired with
        # it by the timestamp at the front of its name.
        record = {
            "provider": provider,
            "endpoint": endpoint,
            "input": payload if phase == "request" else None,
            "payload": payload,
        }
        path = directory / f"{stamp}-{_slug(provider + endpoint)}-{phase}.json"
        path.write_text(json.dumps(record, indent=1, default=str), encoding="utf-8")
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# run outcomes
# --------------------------------------------------------------------------- #

def _settle(status: int, body: dict) -> object:
    """A terminal run record -> its output; anything else raises.

    The rules, as measured against the live API:

    - HTTP 402 is always the wallet, whatever else the body happens to hold.
    - COMPLETED with `providerResponse.httpStatus` 404 is "no data": the
      provider had nothing for this input. Not a failure, and not charged — the
      empty output is the answer, so it is returned rather than raised.
    - COMPLETED with `providerResponse.httpStatus` 402 is the provider's own
      balance running out, which Monid surfaces as HTTP 502 with a full body.
      Uncharged, and a retry only repeats it: an operator has to fund the
      provider account, so it is raised as a fault, not smoothed over as "no
      data".
    - COMPLETED with any *other* provider 4xx is the provider *rejecting the
      input* — measured 2026-12-15: an Apify actor missing a required field came
      back COMPLETED with `providerResponse.httpStatus: 400`, `cost 0` and
      `output: null`. Returning that null made a bad payload indistinguishable
      from "this account does not exist", which is exactly the false negative
      the callers are built to avoid. It is raised instead, with the provider's
      own message, because the fix is a corrected payload, not a retry. A
      provider 5xx is raised too, worded as the provider's failure: the caller
      must not "fix" a payload that was fine.
    - BLOCKED arrives under a plain HTTP 200 from a workspace budget control, so
      it has to be read out of the body; checking only for a 402 waits forever.
    - FAILED is Monid's own fault. A provider that rejected the input is a 404
      or a 4xx providerResponse inside a COMPLETED run, never FAILED.
    """
    if status == 402:
        raise MonidFundsError(
            f"{_describe(status, body)} — 402 from /v1/run is the wallet; top it "
            "up before retrying. Nothing ran."
        )

    run_status = body.get("status")
    if isinstance(run_status, str) and run_status in TERMINAL:
        provider_http = _provider_http(body)

        # Checked across every terminal status, not just COMPLETED: whichever
        # status the record wears, a provider 402 is an operator-funding
        # problem and must not be reported as this caller's bad input.
        if provider_http == 402:
            raise MonidError(
                f"run ended {run_status} under HTTP {status} because the "
                f"provider itself returned 402 (out of balance). Nothing was "
                f"charged and a retry will fail the same way: the provider "
                f"account needs funding ({_detail(body)})."
            )
        if run_status == "COMPLETED":
            if provider_http in (None, 200, 201, 202, 204, 404):
                # 404 is "the provider had nothing for this input" — a real
                # answer, and the empty output is it.
                return body.get("output")
            if provider_http is not None and 500 <= provider_http:
                raise MonidError(
                    f"the provider failed this run (provider HTTP {provider_http}, "
                    f"run COMPLETED under HTTP {status}, nothing charged). This is "
                    f"the provider's fault, not the payload's: leave the run alone "
                    f"and retry later ({_detail(body)})."
                )
            raise MonidError(
                f"the provider rejected the input (provider HTTP {provider_http}, "
                f"run COMPLETED under HTTP {status}, nothing charged). Fix the "
                f"payload; a retry sends the same one ({_detail(body)})."
            )
        if run_status == "BLOCKED":
            raise MonidFundsError(
                f"run is BLOCKED by a workspace budget or balance control "
                f"(HTTP {status}). Raise the budget before retrying "
                f"({_detail(body)})."
            )
        if run_status == "FAILED":
            raise MonidError(
                f"run FAILED inside Monid's own infrastructure (HTTP {status}), "
                f"not because of the provider's answer ({_detail(body)})."
            )
        raise MonidError(
            f"run ended {run_status} (HTTP {status}); it will not finish. "
            f"Do not re-POST it automatically ({_detail(body)})."
        )

    error_code = body.get("errorCode")
    if status == 409 and error_code == "IDEMPOTENCY_KEY_IN_USE":
        raise MonidError(
            f"{_describe(status, body)} — this key is still in flight. Repeat "
            "the call with the same key shortly; a different key would bill twice."
        )
    if status == 422 and error_code == "IDEMPOTENCY_KEY_REUSED":
        raise MonidError(
            f"{_describe(status, body)} — this key was already used with a "
            "different body. Mint a new key per distinct input."
        )
    raise MonidError(_describe(status, body))


def _poll(run_id: str, *, poll_interval: float, max_wait: int, timeout: int) -> object:
    """Wait for an async run. Returns its output or raises.

    The sleep comes before the first GET: a 202 says the run is only READY, so
    an immediate poll cannot be terminal and is a wasted round trip. Running out
    of `max_wait` is reported with the run id and the GET path, never as a
    failure — the run is paid for and still on the server, and a second POST is
    the one mistake that spends twice.
    """
    path = f"/v1/runs/{run_id}"
    deadline = time.monotonic() + max_wait
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MonidError(
                f"run {run_id} was still not terminal after {max_wait}s. It is "
                f"paid for and still on the server — collect it with GET {path}. "
                "Do not POST /v1/run again."
            )
        time.sleep(min(poll_interval, remaining))

        try:
            status, body = _call("GET", path, None, {}, timeout)
        except MonidError as exc:
            # A dropped poll must not look like a dropped run: the run is on the
            # server and re-POSTing would pay for it a second time.
            raise MonidError(
                f"polling run {run_id} failed ({exc}). The run is already paid "
                f"for and still on the server — collect it with GET {path}."
            ) from exc
        run_status = body.get("status")
        if not isinstance(run_status, str):
            raise MonidError(
                f"polling run {run_id} returned no run record "
                f"({_describe(status, body)}). The run is still on the server: "
                f"GET {path}."
            )
        if run_status in TERMINAL:
            return _settle(status, body)
        # READY / RUNNING / anything else not terminal: keep waiting.


# --------------------------------------------------------------------------- #
# verbs
# --------------------------------------------------------------------------- #

def inspect(provider: str, endpoint: str, *, timeout: int = 30) -> dict:
    """The endpoint's contract. Free — the one Monid call that does not bill.

    Returns the body as-is: `input` is the request schema split into
    `pathParams` / `queryParams` / `body` (the same shape `/v1/run` takes, so an
    Apify actor's payload is the `body` section), plus `price`, `notes`, and
    `metrics.runTimeMs.{p50,p95}`. Call this before building a payload: a wrong
    field name costs a round trip at best, and a paid run with an empty input at
    worst.
    """
    status, body = _call(
        "POST", "/v1/inspect",
        {"provider": provider, "endpoint": endpoint}, {}, timeout,
    )
    if status >= 400:
        raise MonidError(_describe(status, body))
    return body


def run(provider: str, endpoint: str, payload: dict, *,
        idempotency_key: str | None = None, poll_interval: float = 2.0,
        max_wait: int | None = None, timeout: int = 30) -> object:
    """Execute one billed call and return the run's `output`.

    Sync providers answer inside the POST; Apify answers 202 with a run id and is
    polled every `poll_interval` seconds up to `max_wait`, which defaults to
    `config.MONID_TIMEOUT_S` (`AMS_AGENT_TIMEOUT`) so an operator can cap a
    profile without editing code. On success the output is written to
    `config.paid_log_dir()` before returning.

    `idempotency_key` is the caller's de-duplication handle. The same key with
    the same body is one call — a 409 `IDEMPOTENCY_KEY_IN_USE` means the first
    is still in flight and repeating the key shortly is the safe retry. The same
    key with a different body is refused with 422 `IDEMPOTENCY_KEY_REUSED` and
    needs a new key.

    Raises `MonidFundsError` when the wallet or a workspace budget is the reason
    (HTTP 402, or a `BLOCKED` run) and `MonidError` for everything else. A
    provider that found nothing is not an exception: it returns COMPLETED with a
    null or empty output and no charge.
    """
    headers: dict[str, str] = {}
    if idempotency_key is not None:
        _check_idempotency_key(idempotency_key)
        headers["idempotency-key"] = idempotency_key

    if max_wait is None:
        max_wait = config.MONID_TIMEOUT_S

    _paid_log(provider, endpoint, "request", payload)

    status, body = _call(
        "POST", "/v1/run",
        {"provider": provider, "endpoint": endpoint, "input": payload},
        headers, timeout,
    )

    run_status = body.get("status")
    if status < 400 and isinstance(run_status, str) and run_status not in TERMINAL:
        run_id = body.get("runId")
        if not isinstance(run_id, str) or not run_id:
            raise MonidError(
                f"run accepted as {run_status} but the reply carries no runId: "
                f"{json.dumps(body, default=str)[:300]}"
            )
        output = _poll(run_id, poll_interval=poll_interval,
                       max_wait=max_wait, timeout=timeout)
    else:
        output = _settle(status, body)

    _paid_log(provider, endpoint, "output", output)
    return output


# --------------------------------------------------------------------------- #
# zero-spend transport check
# --------------------------------------------------------------------------- #

if __name__ == "__main__":
    # From the repo root: .venv/bin/python -m api.monid
    info = inspect("apify", "/apify/instagram-profile-scraper")
    print("price:", json.dumps(info.get("price"), default=str))
    schema = info.get("input")
    schema = schema if isinstance(schema, dict) else {}
    for section in ("pathParams", "queryParams", "body"):
        fields = schema.get(section)
        names = sorted(fields) if isinstance(fields, dict) else []
        print(f"{section}: {', '.join(names) if names else '(none)'}")

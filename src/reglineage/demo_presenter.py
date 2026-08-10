"""Pure terminal rendering for the opt-in NYC Taxi demo presentation."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence


TOTAL_REHEARSAL_STEPS = 22

_STEP_LABELS = {
    1: "REPLAY BASELINE",
    2: "MCP SURFACE",
    3: "PLAN CREATED",
    4: "PLAN APPROVAL",
    5: "RESULT SEALED",
    6: "RESULT APPROVAL",
    7: "RESULT RELEASED",
    8: "GOVERNANCE CHANGED",
    9: "REVALIDATION",
    10: "TARGETED STOP",
    11: "FIXED REPAIR",
    12: "REPAIR APPROVAL",
    13: "PHYSICAL CANDIDATE",
    14: "CANDIDATE MANIFEST",
    15: "PUBLICATION APPROVAL",
    16: "DATAHUB READBACK",
    17: "REPLACEMENT",
    18: "FRESH PROCESS",
    19: "FRESH PLAN",
    20: "FRESH PLAN APPROVAL",
    21: "FRESH RESULT",
    22: "FRESH RELEASE",
}

_ANSI = {
    "blue": "\x1b[34m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "red": "\x1b[31m",
    "gray": "\x1b[90m",
}
_RESET = "\x1b[0m"


def _safe_text(value: object) -> str:
    return "".join(character if character.isprintable() else "?" for character in str(value))


def shorten_identifier(value: object, *, head: int = 10, tail: int = 6) -> str:
    """Return a terminal-safe display form; never use it as an input binding."""

    if head < 1 or tail < 1:
        raise ValueError("head and tail must be positive")
    text = _safe_text(value)
    if not text:
        return "NOT_AVAILABLE"
    if len(text) <= head + tail + 1:
        return text
    return f"{text[:head]}…{text[-tail:]}"


def _color_enabled(
    *,
    presentation: bool,
    is_tty: bool,
    no_color: bool,
    environ: Mapping[str, str] | None,
) -> bool:
    environment = os.environ if environ is None else environ
    return presentation and is_tty and not no_color and "NO_COLOR" not in environment


def _paint(text: str, tone: str, *, color: bool) -> str:
    return f"{_ANSI[tone]}{text}{_RESET}" if color else text


def _present(record: Mapping[str, object], key: str) -> bool:
    if key not in record or record[key] is None or record[key] == "":
        return False
    value = record[key]
    return not isinstance(value, (list, tuple, set, frozenset, dict)) or bool(value)


def _add_value(
    parts: list[str],
    record: Mapping[str, object],
    key: str,
    *,
    label: str | None = None,
) -> None:
    if _present(record, key):
        value = _safe_text(record[key])
        parts.append(value if label is None else f"{label} {value}")


def _add_identifier(
    parts: list[str],
    record: Mapping[str, object],
    key: str,
    label: str,
) -> None:
    if _present(record, key):
        parts.append(f"{label} {shorten_identifier(record[key])}")


def _add_approval_order(
    parts: list[str], record: Mapping[str, object], key: str
) -> None:
    if key not in record or record[key] is None:
        return
    if record[key] is True:
        parts.append("preceded action")
    elif record[key] is False:
        parts.append("approval ordering NOT PROVEN")
    else:
        parts.append(f"approval ordering {_safe_text(record[key])}")


def _add_process(
    parts: list[str], record: Mapping[str, object], key: str = "approval_process"
) -> None:
    if not _present(record, key):
        return
    value = _safe_text(record[key])
    parts.append(
        "separate CLI/PTY"
        if value == "SEPARATE_TAXI_APPROVE_CLI_PTY"
        else value
    )


def _add_evidence_mode(parts: list[str], record: Mapping[str, object]) -> None:
    if not _present(record, "evidence_mode"):
        return
    value = _safe_text(record["evidence_mode"])
    parts.append(
        {
            "CLIENT_NEUTRAL_IN_PROCESS_PROTOCOL_TEST": "client-neutral in-process protocol",
            "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST": "client-neutral STDIO protocol",
            "INJECTED_GOVERNANCE_EVENT": "INJECTED governance event",
        }.get(value, value)
    )


def _sequence(value: object) -> Sequence[object] | None:
    return value if isinstance(value, (list, tuple)) else None


def _add_states(parts: list[str], record: Mapping[str, object], key: str) -> None:
    values = _sequence(record.get(key))
    if values:
        parts.append(" → ".join(_safe_text(value) for value in values))


def _discovered_tools(value: object) -> str | None:
    discovered = _sequence(value)
    if not discovered:
        return None
    rendered: list[str] = []
    for item in discovered:
        if not isinstance(item, Mapping):
            continue
        identity = ""
        if _present(item, "tool_id"):
            identity = shorten_identifier(item["tool_id"], head=14, tail=4)
        if _present(item, "version"):
            version = _safe_text(item["version"])
            identity = f"{identity}@{version}" if identity else version
        if _present(item, "lifecycle"):
            lifecycle = _safe_text(item["lifecycle"])
            identity = f"{identity} {lifecycle}" if identity else lifecycle
        if identity:
            rendered.append(identity)
    return ", ".join(rendered) or None


def _status_tone(status: object) -> str:
    value = _safe_text(status).upper()
    if value in {"PASS", "PROVEN", "ACTIVE", "READY", "VERIFIED"}:
        return "green"
    if value in {"FAILED", "FAIL", "ERROR", "SUSPENDED", "NOT_READY"}:
        return "red"
    if value in {"PENDING_REVALIDATION", "QUARANTINED", "PENDING"}:
        return "yellow"
    return "gray"


def _step_line(
    number: int,
    label: str,
    details: list[str],
    status: object | None,
    *,
    color: bool,
) -> str:
    prefix = _paint(f"[{number:02d}/{TOTAL_REHEARSAL_STEPS}]", "blue", color=color)
    body = " · ".join(details) if details else "NOT_AVAILABLE"
    line = f"{prefix} {label:<20} {body}"
    if status is not None and status != "":
        value = _safe_text(status)
        line += "  " + _paint(value, _status_tone(value), color=color)
    return line


def render_rehearsal_header(
    *,
    presentation: bool,
    is_tty: bool,
    no_color: bool = False,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Render the truthful, static heading for the canonical rehearsal."""

    color = _color_enabled(
        presentation=presentation,
        is_tty=is_tty,
        no_color=no_color,
        environ=environ,
    )
    title = _paint("REG LINEAGE  /  GOVERNED TAXI REHEARSAL", "blue", color=color)
    return title + "\nHistorical source · accelerated replay · local deterministic proof"


def render_rehearsal_step(
    step: Mapping[str, object],
    *,
    presentation: bool,
    is_tty: bool,
    no_color: bool = False,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Render one completed canonical step without reading or changing runtime state."""

    number = step.get("step")
    if isinstance(number, bool) or not isinstance(number, int) or number not in _STEP_LABELS:
        raise ValueError("rehearsal step must be an integer from 1 through 22")
    color = _color_enabled(
        presentation=presentation,
        is_tty=is_tty,
        no_color=no_color,
        environ=environ,
    )
    parts: list[str] = []

    if number == 1:
        _add_value(parts, step, "mode")
        _add_value(parts, step, "readiness")
        _add_identifier(parts, step, "watermark", "watermark")
        _add_identifier(parts, step, "baseline_observation_id", "observation")
        _add_identifier(parts, step, "baseline_snapshot_hash", "snapshot")
    elif number == 2:
        if _present(step, "tool_count"):
            parts.append(f"{_safe_text(step['tool_count'])} registered tools")
        _add_evidence_mode(parts, step)
    elif number == 3:
        _add_identifier(parts, step, "plan_hash", "plan")
    elif number == 4:
        _add_identifier(parts, step, "approval_hash", "approval")
        _add_value(parts, step, "channel")
        _add_process(parts, step)
        _add_approval_order(parts, step, "approval_precedes_authorized_action")
    elif number == 5:
        _add_identifier(parts, step, "result_hash", "result")
    elif number == 6:
        _add_identifier(parts, step, "approval_hash", "approval")
        _add_value(parts, step, "channel")
        _add_process(parts, step)
        _add_approval_order(parts, step, "approval_precedes_authorized_action")
    elif number == 7:
        _add_identifier(parts, step, "release_hash", "release")
    elif number == 8:
        _add_evidence_mode(parts, step)
        _add_identifier(parts, step, "mutation_hash", "mutation")
    elif number == 9:
        _add_states(parts, step, "states")
        _add_identifier(parts, step, "event_id", "event")
        _add_identifier(parts, step, "observation_id", "observation")
        _add_value(parts, step, "event_effect")
        _add_value(parts, step, "event_source")
        _add_value(parts, step, "event_truth_label", label="event truth")
        _add_value(parts, step, "observation_truth_label", label="observation truth")
        if step.get("event_delivered") is True:
            parts.append("event delivered")
        elif step.get("event_delivered") is False:
            parts.append("event NOT delivered")
    elif number == 10:
        _add_value(parts, step, "affected_state", label="affected")
        _add_value(parts, step, "zone_state", label="zone")
        _add_value(parts, step, "overall_state", label="overall")
        _add_identifier(parts, step, "fallback_release_hash", "fallback release")
    elif number == 11:
        _add_identifier(parts, step, "proposal_hash", "proposal")
        _add_identifier(parts, step, "ddl_hash", "DDL")
    elif number == 12:
        _add_identifier(parts, step, "repair_approval_hash", "approval")
        _add_value(parts, step, "channel")
        _add_process(parts, step)
        _add_approval_order(parts, step, "approval_precedes_authorized_action")
    elif number == 13:
        _add_value(parts, step, "candidate_status")
        _add_identifier(parts, step, "validation_hash", "validation")
    elif number == 14:
        _add_identifier(parts, step, "candidate_manifest_hash", "manifest")
    elif number == 15:
        _add_identifier(parts, step, "publication_approval_hash", "approval")
        _add_identifier(parts, step, "manifest_hash", "manifest")
        _add_process(parts, step)
        _add_approval_order(parts, step, "approval_precedes_authorized_action")
    elif number == 16:
        _add_identifier(parts, step, "publication_evidence_hash", "publication")
        _add_identifier(parts, step, "fresh_readback_hash", "readback")
        _add_value(parts, step, "readback_status")
    elif number == 17:
        _add_value(parts, step, "replacement_state", label="replacement")
        _add_value(parts, step, "old_state", label="old lease")
        _add_identifier(parts, step, "replacement_lease_hash", "lease")
    elif number == 18:
        _add_evidence_mode(parts, step)
        discovered = _discovered_tools(step.get("discovered"))
        if discovered:
            parts.append(discovered)
    elif number == 19:
        _add_identifier(parts, step, "plan_hash", "plan")
    elif number == 20:
        _add_identifier(parts, step, "plan_approval_hash", "approval")
        _add_process(parts, step)
        _add_approval_order(parts, step, "approval_precedes_authorized_action")
    elif number == 21:
        _add_identifier(parts, step, "result_hash", "result")
        _add_identifier(parts, step, "result_approval_hash", "approval")
        _add_process(parts, step)
        _add_approval_order(parts, step, "approval_precedes_authorized_action")
    else:
        _add_identifier(parts, step, "release_hash", "release")
        aggregate = _sequence(step.get("aggregate"))
        if aggregate is not None:
            parts.append(f"{len(aggregate)} aggregate groups")
        _add_evidence_mode(parts, step)

    return _step_line(number, _STEP_LABELS[number], parts, step.get("status"), color=color)


def _completed_steps(result: Mapping[str, object]) -> tuple[int, bool]:
    steps = _sequence(result.get("steps"))
    if steps is None:
        return 0, False
    proven = [
        item
        for item in steps
        if isinstance(item, Mapping) and item.get("status") == "PROVEN"
    ]
    complete = (
        len(steps) == TOTAL_REHEARSAL_STEPS
        and len(proven) == TOTAL_REHEARSAL_STEPS
        and {item.get("step") for item in proven}
        == set(range(1, TOTAL_REHEARSAL_STEPS + 1))
    )
    return len(proven), complete


def render_rehearsal_footer(
    result: Mapping[str, object],
    *,
    presentation: bool,
    is_tty: bool,
    no_color: bool = False,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Render success only from a complete PASS result; all other inputs fail closed."""

    color = _color_enabled(
        presentation=presentation,
        is_tty=is_tty,
        no_color=no_color,
        environ=environ,
    )
    completed, all_proven = _completed_steps(result)
    if result.get("status") == "PASS" and all_proven:
        parts = [f"{completed}/{TOTAL_REHEARSAL_STEPS} PROVEN"]
        if _present(result, "evidence_hash"):
            parts.append(f"evidence {shorten_identifier(result['evidence_hash'])}")
        headline = _paint("DEMO PROOF COMPLETE", "green", color=color)
        return (
            headline
            + " · "
            + " · ".join(parts)
            + "\nFix the incident once. Every agent inherits the verified resolution."
        )

    parts = [
        f"status {_safe_text(result.get('status', 'FAILED'))}",
        f"{completed}/{TOTAL_REHEARSAL_STEPS} PROVEN",
    ]
    _add_value(parts, result, "failed_step", label="failed step")
    _add_value(parts, result, "error_type", label="error")
    headline = _paint("DEMO PROOF FAILED", "red", color=color)
    return headline + " · " + " · ".join(parts)


def _watch_line(tag: str, parts: list[str], tone: str, *, color: bool) -> str:
    label = f"[{tag}]".ljust(13)
    body = " · ".join(parts) if parts else "NOT_AVAILABLE"
    return _paint(label, tone, color=color) + body


def _watch_states(value: object) -> tuple[list[str], set[str]]:
    items = _sequence(value)
    if not items:
        return [], set()
    rendered: list[str] = []
    states: set[str] = set()
    for item in items:
        if not isinstance(item, Mapping):
            continue
        parts: list[str] = []
        if _present(item, "tool_id"):
            parts.append(shorten_identifier(item["tool_id"], head=18, tail=4))
        if _present(item, "lease_id"):
            parts.append(f"lease {shorten_identifier(item['lease_id'])}")
        if _present(item, "state"):
            state = _safe_text(item["state"])
            states.add(state)
            parts.append(state)
        if parts:
            rendered.append(" ".join(parts))
    return rendered, states


def render_watcher_record(
    record: Mapping[str, object],
    *,
    presentation: bool,
    is_tty: bool,
    no_color: bool = False,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Render one existing watcher record as a compact, truth-preserving timeline."""

    color = _color_enabled(
        presentation=presentation,
        is_tty=is_tty,
        no_color=no_color,
        environ=environ,
    )
    record_type = _safe_text(record.get("record_type", ""))
    terminal_state = _safe_text(record.get("terminal_state", ""))
    if record_type == "INTERRUPTED" or terminal_state == "INTERRUPTED":
        exit_code = _safe_text(record.get("exit_code", 130))
        return _watch_line(
            "INTERRUPTED",
            ["Watcher interrupted", f"exit {exit_code}", "no success claimed"],
            "yellow",
            color=color,
        )

    lines: list[str] = []
    if record_type in {"BASELINE_READY", "BASELINE_NOT_READY"}:
        ready = record_type == "BASELINE_READY" and record.get("readiness") is True
        parts = ["Baseline accepted" if ready else "Baseline not ready"]
        modes = _sequence(record.get("processing_modes"))
        if modes:
            parts.append("/".join(_safe_text(mode) for mode in modes))
        _add_value(parts, record, "baseline_origin")
        if _present(record, "max_polls"):
            parts.append(f"bounded to {_safe_text(record['max_polls'])} polls")
        if not ready:
            _add_value(parts, record, "disposition")
        lines.append(
            _watch_line(
                "READY" if ready else "NOT READY",
                parts,
                "green" if ready else "red",
                color=color,
            )
        )

    event_present = _present(record, "event_id")
    if event_present:
        parts = [f"event {shorten_identifier(record['event_id'])}"]
        if _present(record, "poll_number"):
            parts.append(f"poll {_safe_text(record['poll_number'])}")
        _add_value(parts, record, "event_effect")
        _add_value(parts, record, "event_source")
        _add_value(parts, record, "event_truth_label", label="event truth")
        _add_value(parts, record, "observation_truth_label", label="observation truth")
        lines.append(_watch_line("OBSERVED", parts, "blue", color=color))
        if record.get("delivered") is True:
            bound = terminal_state == "OBSERVED_DELIVERED_BOUND"
            parts = [
                "Event delivered and bound to durable observation"
                if bound
                else "Event durably delivered"
            ]
            _add_identifier(parts, record, "observation_id", "observation")
            lines.append(
                _watch_line(
                    "BOUND" if bound else "DELIVERED",
                    parts,
                    "green" if bound else "blue",
                    color=color,
                )
            )
        elif record.get("delivered") is False:
            lines.append(
                _watch_line(
                    "DELIVERY",
                    ["Durable delivery NOT CONFIRMED"],
                    "yellow",
                    color=color,
                )
            )
    elif record_type not in {"BASELINE_READY", "BASELINE_NOT_READY"}:
        poll_number = record.get("poll_number")
        poll = (
            f"{poll_number:02d}"
            if isinstance(poll_number, int) and not isinstance(poll_number, bool)
            else _safe_text("?" if poll_number is None else poll_number)
        )
        disposition = _safe_text(record.get("disposition", "NOT_AVAILABLE"))
        message = (
            "No affected capability"
            if disposition == "CHANGED_IRRELEVANT"
            else "No relevant change"
        )
        lines.append(
            _watch_line(f"POLL {poll}", [message, disposition], "gray", color=color)
        )

    affected, states = _watch_states(record.get("capability_states"))
    tools = _sequence(record.get("affected_tools"))
    if tools:
        affected.insert(
            0,
            "tools "
            + ", ".join(shorten_identifier(tool, head=18, tail=4) for tool in tools),
        )
    if affected:
        tag = "PENDING" if states == {"PENDING_REVALIDATION"} else "AFFECTED"
        tone = "yellow" if "PENDING_REVALIDATION" in states else "red"
        lines.append(_watch_line(tag, affected, tone, color=color))

    unaffected, unaffected_states = _watch_states(
        record.get("unaffected_capability_states")
    )
    if unaffected:
        lines.append(
            _watch_line(
                "ACTIVE" if unaffected_states == {"ACTIVE"} else "UNAFFECTED",
                unaffected,
                "green" if unaffected_states == {"ACTIVE"} else "gray",
                color=color,
            )
        )

    if terminal_state == "BOUNDED_TIMEOUT":
        limit = record.get("max_polls", record.get("poll_number"))
        parts = ["Observed → delivered → bound did not complete"]
        if limit is not None:
            parts[0] += f" within {_safe_text(limit)} polls"
        parts.extend(("exit 3: bounded timeout", "not success"))
        lines.append(_watch_line("TIMEOUT", parts, "red", color=color))
        if _present(record, "recovery_command"):
            lines.append(
                _watch_line(
                    "RECOVER",
                    [_safe_text(record["recovery_command"])],
                    "yellow",
                    color=color,
                )
            )
    elif terminal_state == "OBSERVATION_BIND_FAILED":
        parts = ["Durable observation binding failed", "exit 4", "not success"]
        _add_value(parts, record, "binding_error", label="error")
        lines.append(_watch_line("BIND FAILED", parts, "red", color=color))
        if _present(record, "recovery_command"):
            lines.append(
                _watch_line(
                    "RECOVER",
                    [_safe_text(record["recovery_command"])],
                    "yellow",
                    color=color,
                )
            )

    return "\n".join(lines) if lines else _watch_line(
        "WATCHER", ["NOT_AVAILABLE"], "gray", color=color
    )

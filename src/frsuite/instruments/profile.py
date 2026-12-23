"""Device profiles: loading, validation and coverage report.

A device profile is a YAML file (``docs/device_profiles.md``) validated against the JSON schema
``schema/device-profile.schema.json``. Shipped profiles live in ``instruments/profiles`` and can
be loaded by id (e.g. ``load_profile("anritsu-ms9740a")``); user profiles by path.

Validation errors are reported in plain language with the location in the file
(e.g. ``actions → set_span → write: 123 is not of type 'string'``). After the schema check,
references between actions (``readback``, ``choices_from``, ``safe_state``) are checked too.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from string import Formatter
from typing import Any

from frsuite.core.project import USED_PROFILES
from frsuite.instruments.roles import ROLES

__all__ = [
    "Action",
    "Coverage",
    "DeviceProfile",
    "ProfileError",
    "coverage",
    "list_shipped_profiles",
    "load_profile",
    "parse_profile",
    "used_before",
]

SCHEMA_NAME = "frsuite.device-profile"
SCHEMA_NAMES = (SCHEMA_NAME, "fbgsuite.device-profile")  # also profiles of the former FBG Suite
SCHEMA_VERSION = 1


class ProfileError(ValueError):
    """The profile is invalid. ``problems`` lists every problem found."""

    def __init__(self, source: str, problems: list[str]) -> None:
        """Create the error for ``source`` (file name or id) with a list of problems."""
        self.source = source
        self.problems = problems
        super().__init__(f"Invalid device profile '{source}':\n  - " + "\n  - ".join(problems))


@dataclass(frozen=True)
class Action:
    """One action of a profile (see the schema for the meaning of every field)."""

    name: str
    write: str | None = None
    query: str | None = None
    value: dict[str, Any] | None = None
    returns: dict[str, Any] | None = None
    readback: str | None = None
    tolerance: dict[str, float] | None = None
    timeout_ms: int | None = None
    delay_after_s: float = 0.0
    log: str = "full"
    description: str = ""

    @property
    def unit(self) -> str:
        """Unit of the value (set actions) or of the answer (query actions)."""
        spec = self.value or self.returns or {}
        return str(spec.get("unit", ""))


@dataclass
class DeviceProfile:
    """A validated device profile."""

    id: str
    label: str
    role: str
    actions: dict[str, Action]
    device: dict[str, Any] = field(default_factory=dict)
    connection: dict[str, Any] = field(default_factory=dict)
    timing: dict[str, float] = field(default_factory=dict)
    properties: dict[str, Any] = field(default_factory=dict)
    manual_parameters: list[dict[str, Any]] = field(default_factory=list)
    transfer_formats: dict[str, dict[str, Any]] = field(default_factory=dict)
    default_transfer_format: str | None = None
    safe_state: list[str] = field(default_factory=list)
    source: str = ""

    @property
    def version(self) -> str | None:
        """Version of the profile."""
        v = self.device.get("profile_version")
        return None if v is None else str(v)

    def has(self, action: str) -> bool:
        """True if the profile defines the action."""
        return action in self.actions

    def resource(self, address: str) -> str:
        """VISA resource for an address: a full resource string is used as it is."""
        if "::" in address:
            return address
        template = self.connection.get("resource_template", "TCPIP0::{host}::inst0::INSTR")
        return str(template).format(host=address)


@dataclass
class Coverage:
    """Which actions of the role a profile provides."""

    role: str
    present_required: list[str]
    missing_required: list[str]
    present_optional: list[str]
    missing_optional: list[str]
    extra: list[str]

    @property
    def usable(self) -> bool:
        """True if every required action is present."""
        return not self.missing_required

    def to_text(self) -> str:
        """Readable report for the import dialog and the command line."""
        spec = ROLES[self.role]
        lines = [f"Role: {spec.label}", f"Usable: {'yes' if self.usable else 'NO'}"]
        for title, names in (
            ("Missing required actions", self.missing_required),
            (
                "Missing optional actions (controls disabled, values 'not_supported')",
                self.missing_optional,
            ),
            ("Present actions", self.present_required + self.present_optional),
            ("Additional actions (usable in the SCPI console)", self.extra),
        ):
            if names:
                lines.append(f"{title}:")
                lines += [f"  - {n}: {spec.all_actions().get(n, '')}".rstrip(": ") for n in names]
        lines.append("Recommendation: test every action once in the SCPI console before measuring.")
        return "\n".join(lines)


def coverage(profile: DeviceProfile) -> Coverage:
    """Compare the actions of a profile with the actions its role needs."""
    spec = ROLES[profile.role]
    names = set(profile.actions)
    return Coverage(
        profile.role,
        [a for a in spec.required if a in names],
        [a for a in spec.required if a not in names],
        [a for a in spec.optional if a in names],
        [a for a in spec.optional if a not in names],
        sorted(names - set(spec.all_actions())),
    )


def _schema() -> dict[str, Any]:
    text = (
        resources.files("frsuite.instruments")
        .joinpath("schema/device-profile.schema.json")
        .read_text(encoding="utf-8")
    )
    data: dict[str, Any] = json.loads(text)
    return data


def _format_error(err: Any) -> str:
    path = " → ".join(str(p) for p in err.absolute_path) or "(top level)"
    return f"{path}: {err.message}"


def parse_profile(data: Any, source: str = "<profile>") -> DeviceProfile:
    """Validate a profile given as a dictionary and build a :class:`DeviceProfile`.

    Raises:
        ProfileError: With every problem found.
    """
    try:
        import jsonschema
    except ImportError as exc:  # pragma: no cover - dependency missing
        raise ImportError(
            "Device profiles need 'jsonschema' (pip install fiber-resonance-suite[instruments])."
        ) from exc
    if not isinstance(data, dict):
        raise ProfileError(source, ["the file does not contain a mapping (key: value pairs)"])
    if (
        data.get("schema_version") not in (None, SCHEMA_VERSION)
        and data.get("schema") in SCHEMA_NAMES
    ):
        raise ProfileError(
            source,
            [
                f"schema_version {data.get('schema_version')!r} is not supported "
                f"(expected {SCHEMA_VERSION})"
            ],
        )
    validator = jsonschema.Draft202012Validator(_schema())
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        raise ProfileError(source, [_format_error(e) for e in errors])

    actions = {
        name: Action(
            name=name,
            write=a.get("write"),
            query=a.get("query"),
            value=a.get("value"),
            returns=a.get("returns"),
            readback=a.get("readback"),
            tolerance=a.get("tolerance"),
            timeout_ms=a.get("timeout_ms"),
            delay_after_s=float(a.get("delay_after_s", 0.0)),
            log=a.get("log", "full"),
            description=a.get("description", ""),
        )
        for name, a in data["actions"].items()
    }
    problems: list[str] = []
    for a in actions.values():
        problems += _placeholder_problems(a)
        if a.readback and a.readback not in actions:
            problems.append(f"actions → {a.name} → readback: unknown action '{a.readback}'")
        if a.readback and actions.get(a.readback) and not actions[a.readback].query:
            problems.append(f"actions → {a.name} → readback: '{a.readback}' has no query")
        if a.write and "{value" in a.write and not a.value:
            problems.append(
                f"actions → {a.name}: the command uses {{value}} but 'value' is not described"
            )
        if a.value and a.value.get("type") == "choice" and not a.value.get("choices"):
            problems.append(f"actions → {a.name} → value: type 'choice' needs 'choices'")
        ref = (a.returns or {}).get("choices_from")
        if ref and (ref not in actions or not (actions[ref].value or {}).get("choices")):
            problems.append(f"actions → {a.name} → returns → choices_from: '{ref}' has no choices")
        if a.query is None and a.returns is not None:
            problems.append(f"actions → {a.name}: 'returns' without 'query'")
    for name in data.get("safe_state", []):
        if name not in actions:
            problems.append(f"safe_state: unknown action '{name}'")
    fmt = data.get("default_transfer_format")
    if fmt and fmt not in data.get("transfer_formats", {}):
        problems.append(f"default_transfer_format: unknown format '{fmt}'")
    if problems:
        raise ProfileError(source, problems)

    dev = data["device"]
    return DeviceProfile(
        id=dev["id"],
        label=dev["label"],
        role=dev["role"],
        actions=actions,
        device=dict(dev),
        connection=dict(data.get("connection", {})),
        timing={k: float(v) for k, v in data.get("timing", {}).items()},
        properties=dict(data.get("properties", {})),
        manual_parameters=list(data.get("manual_parameters", [])),
        transfer_formats=dict(data.get("transfer_formats", {})),
        default_transfer_format=fmt,
        safe_state=list(data.get("safe_state", [])),
        source=source,
    )


_VALUE_FORMAT = re.compile(r"[<>^=]?[+\- ]?[#0]?\d{0,2},?(\.\d{1,2})?[a-zA-Z%]?")


def _placeholder_problems(act: Action) -> list[str]:
    """Only ``{value}`` with a short number format and ``{channel}`` may appear in a command."""
    where = f"actions → {act.name}"
    template = act.write if act.write is not None else act.query or ""
    try:
        parts = [(n, s or "", c) for _t, n, s, c in Formatter().parse(template) if n is not None]
    except ValueError as exc:
        return [f"{where}: braces in the command: {exc}"]
    out = []
    for name, spec, conversion in parts:
        plain = not conversion and _VALUE_FORMAT.fullmatch(spec) is not None
        if not (plain and (name == "value" or (name == "channel" and not spec))):
            out.append(f"{where}: unknown placeholder {{{name}{':' if spec else ''}{spec}}}")
    return out


def used_before(profile: DeviceProfile, idn: str = "") -> bool:
    """True if the program has been used with this instrument (shipped profile, matching IDN)."""
    if profile.role == "manual":
        return True
    if profile.id not in USED_PROFILES or not profile.source.startswith("shipped:"):
        return False
    expected = str(profile.connection.get("idn_contains", ""))
    return not idn or expected.lower() in idn.lower()


def list_shipped_profiles() -> list[str]:
    """Ids of the profiles shipped with Fiber Resonance Suite."""
    folder = resources.files("frsuite.instruments").joinpath("profiles")
    return sorted(
        p.name[:-5].replace("_", "-") for p in folder.iterdir() if p.name.endswith(".yaml")
    )


def load_profile(path_or_id: str | Path) -> DeviceProfile:
    """Load a profile from a YAML file or a shipped profile by id.

    Raises:
        ProfileError: If the file is invalid.
        FileNotFoundError: If neither a file nor a shipped profile with this name exists.
    """
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - dependency missing
        raise ImportError(
            "Device profiles need 'PyYAML' (pip install fiber-resonance-suite[instruments])."
        ) from exc
    path = Path(path_or_id)
    if path.suffix.lower() in (".yaml", ".yml") and path.exists():
        text, source = path.read_text(encoding="utf-8"), str(path)
    else:
        name = str(path_or_id).replace("-", "_") + ".yaml"
        res = resources.files("frsuite.instruments").joinpath("profiles").joinpath(name)
        if not res.is_file():
            raise FileNotFoundError(
                f"No profile '{path_or_id}'. Shipped profiles: {', '.join(list_shipped_profiles())}"
            )
        text, source = res.read_text(encoding="utf-8"), f"shipped:{path_or_id}"
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ProfileError(source, [f"YAML syntax error: {exc}"]) from exc
    return parse_profile(data, source)

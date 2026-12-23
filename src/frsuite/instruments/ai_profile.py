"""Device profiles written by an AI: the request text, and the check of the answer.

:func:`request_text` builds rules, questions and a template with every action of a role from
:data:`~frsuite.instruments.roles.ROLES`, so the text always matches the program. The user gives it
to an AI together with the programming manual of the instrument.

The answer comes from outside and is treated as data only: :func:`review` finds the YAML text,
refuses what could do harm while reading (aliases, very long texts, control characters), validates
it against the schema and lists every command that would ever be sent, with a warning for commands
that reset, calibrate, delete or switch an output. Nothing is executed or sent here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from frsuite.instruments.profile import (
    Coverage,
    DeviceProfile,
    ProfileError,
    coverage,
    parse_profile,
)
from frsuite.instruments.roles import ROLES

__all__ = ["CommandInfo", "Review", "extract_yaml", "request_text", "review", "template_text"]

MAX_CHARS = 200_000
"""Longer answers are refused (the shipped profiles have less than 10 000 characters)."""

_ROLE_RULES = {
    "osa": """\
- read_axis returns {type: csv, fields: [{name: start, unit: nm}, {name: stop, unit: nm},
  {name: points, type: int}]}.
- read_trace returns {type: float_list, unit: dBm} with the right separator ("whitespace" if the
  values are separated by line breaks or spaces).
- wait_complete is a query that answers only when the sweep is finished, with a long timeout_ms.
- Add "safe_state: [stop_sweep]" if the instrument has a stop command.""",
    "generator": """\
- All actions act on one output channel. The pulses are made with the pulse waveform.
- set_output uses {type: bool, true_command: ..., false_command: ...}.
- Give min and max of frequency, pulse width, amplitude and offset from the data sheet.
- Burst actions: bursts of a fixed number of pulses, repeated by the internal timer.""",
    "scope": """\
- read_curve returns raw values (binary_block or float_list). The program scales them with
  V = (raw - y_offset) * y_multiplier + y_zero and t = x_zero + i * x_increment.
- Commands for one channel contain {channel}, which is replaced by CH1 ... CH4. If
  the instrument writes channels differently, add "properties: {channel_format: \"CHAN{n}\"}" with
  {n} for the number.
- select_channel is "type: choice" with choices such as {command: CHAN1, value: CH1}.
- Add transfer_formats (binary and ASCII), each with the commands to select it, and
  default_transfer_format.""",
}

_QUESTIONS = {
    "osa": (
        "Which part of the *IDN? answer names the model?",
        "How is the instrument reached over LAN (VXI-11, HiSLIP, or a socket with which port)?",
        "Which line ending does it send and expect?",
        "Which resolutions, video bandwidths and numbers of points does it accept, and how "
        "exactly are they written in the command?",
        "In which unit are wavelengths and levels sent and returned?",
    ),
    "generator": (
        "Which part of the *IDN? answer names the model?",
        "How is the instrument reached over LAN (VXI-11, HiSLIP, or a socket with which port)?",
        "Which output channel is used, and how is it written in the commands?",
        "What are the limits of frequency and pulse width for pulses?",
        "Is the pulse width sent in seconds?",
    ),
    "scope": (
        "Which part of the *IDN? answer names the model?",
        "How is the instrument reached over LAN (VXI-11, HiSLIP, or a socket with which port)?",
        "How is a waveform transferred, and how are the raw values scaled to volts and seconds?",
        "Which byte order do binary transfers use?",
    ),
}


def _pair(name: str, actions: dict[str, str]) -> str | None:
    get = f"get_{name[4:]}" if name.startswith("set_") else None
    return get if get in actions else None


def template_text(role: str) -> str:
    """Profile template with every action of a role, to be filled in."""
    spec = ROLES[role]
    actions = spec.all_actions()
    lines = [
        "schema: frsuite.device-profile",
        "schema_version: 1",
        "",
        "device:",
        "  id: <vendor-model, lower case, digits, hyphens>",
        "  label: <vendor and model>",
        f"  role: {role}",
        "  vendor: <vendor>",
        "  model: <model>",
        "  profile_version: 1.0.0",
        '  source: "<manual, version, chapter>"',
        '  notes: "<everything you are unsure about>"',
        "",
        "connection:",
        "  interface: visa",
        '  resource_template: "TCPIP0::{host}::inst0::INSTR"',
        "  timeout_ms: 10000",
        '  idn_contains: "<part of the *IDN? answer>"',
        "",
        "actions:",
    ]
    for title, names in (("required", spec.required), ("optional", spec.optional)):
        lines.append(f"  # ---- {title}")
        for name, text in names.items():
            lines += [f"  # {text}", f"  {name}:"]
            is_set = name.startswith("set_")
            if is_set:
                lines.append('    write: "<command> {value}"')
                lines.append("    value: {type: <type>, unit: <unit>, min: <min>, max: <max>}")
                if (get := _pair(name, actions)) is not None:
                    lines += [f"    readback: {get}", "    tolerance: {rel: 0.000001}"]
            elif name.startswith(("get_", "read_", "identify", "wait_")):
                kind = {"identify": "idn", "read_event_status": "int"}.get(name, "<type>")
                lines.append('    query: "<command>?"')
                lines.append(f"    returns: {{type: {kind}, unit: <unit>}}")
            else:
                lines.append('    write: "<command>"')
    return "\n".join(lines) + "\n"


def request_text(role: str, instrument: str) -> str:
    """Complete request for an AI: task, rules, questions and template.

    Args:
        role: ``osa``, ``generator`` or ``scope``.
        instrument: Vendor and model.
    """
    questions = "\n".join(f"{i}. {q}" for i, q in enumerate(_QUESTIONS[role], start=1))
    name = " ".join(instrument.split()) or "<vendor and model>"
    return f"""\
Instrument: {name}
Role: {role} ({ROLES[role].label})

The programming manual of this instrument is attached. Write a device profile for the program
"Fiber Resonance Suite" as YAML, using only commands that appear in this manual. If no manual is
attached, say so and stop.

First find the answers to these questions in the manual and use them in the profile:
{questions}

Rules:
- Fill in the template below. Use exactly these action names. Every "required" action must be
  present; remove optional actions the instrument does not support.
- Every action has either "write" or "query". {{value}} is the only placeholder for the value
  (Python format, e.g. {{value:.3f}}).
- "value" has type (float, int, string, choice or bool), unit, min and max. "returns" has type
  (float, int, string, bool, idn, choice, csv, float_list or binary_block) and unit.
- Units: wavelengths in nm, frequencies in Hz, times in s, voltages in V, levels in dBm or dB. If
  the instrument expects another unit in a command, write that unit in "unit".
- "tolerance" (abs in the unit, or rel) is the rounding of the instrument when a value is read back.
- Write numbers without exponent (0.000001): YAML reads 1e-6 as text.
- Values the instrument only accepts from a list are "type: choice" with "choices": entries
  {{command: <exact text for the instrument>, label: <readable text>, value: <number in the unit>}}.
  The matching get action uses "returns: {{type: choice, choices_from: <set action>}}".
- read_event_status is the query of the standard event status register, normally *ESR?.
{_ROLE_RULES[role]}
- No commands that reset, preset, calibrate, save, delete or run an autoset.
- One command per action, no line breaks inside commands, no YAML anchors or aliases.
- Mark every command you could not verify in the manual with the YAML comment "# unverified".
- Answer with the YAML file only, in one code block.

Template:
```yaml
{template_text(role)}```
"""


# ---------------------------------------------------------------------- answer
_FENCE = re.compile(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```", re.DOTALL | re.MULTILINE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

_RISKS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\*RST|:?SYST\w*:PRES|FACT\w*|\bPRESET\b", re.I), "resets the instrument"),
    (re.compile(r"\*CAL|(^|[:;\s])CAL\w*[:?\s]|SELFCAL", re.I), "starts a calibration"),
    (re.compile(r"\*SAV|\*RCL|\bRECALL?\b|\bSAVE\b", re.I), "saves or recalls a setup"),
    (re.compile(r"MMEM|\bDEL\w*\b|\bFILESYSTEM\b|\bERASE\b|SYST\w*:SEC", re.I), "changes files"),
    (re.compile(r"AUTOS|(^|:)AUT\w*:?SET", re.I), "changes many settings (autoset)"),
    (re.compile(r"SYST\w*:COMM|:LAN\b", re.I), "changes the interface settings"),
)
_OUTPUT = re.compile(r"(^|[:;\s])OUTP\w*", re.I)


@dataclass(frozen=True)
class CommandInfo:
    """One command of the profile and why it needs a look (empty = nothing special)."""

    where: str
    command: str
    remark: str = ""


@dataclass
class Review:
    """Result of :func:`review`.

    Attributes:
        text: The YAML text found in the answer.
        profile: The profile, or ``None`` if it is not valid.
        problems: Why it cannot be used.
        warnings: What to check before using it.
        commands: Every command of the profile.
        coverage: Actions of the role that are present or missing.
    """

    text: str
    profile: DeviceProfile | None = None
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    commands: list[CommandInfo] = field(default_factory=list)
    coverage: Coverage | None = None

    @property
    def usable(self) -> bool:
        """True if the profile is valid and has all required actions."""
        return self.profile is not None and not self.problems

    def reply_text(self) -> str:
        """Text for the AI that asks to correct the problems."""
        return (
            "The profile has these problems. Please correct them and answer with the complete "
            "YAML file:\n" + "\n".join(f"- {p}" for p in self.problems)
        )


def extract_yaml(answer: str) -> str:
    """The YAML part of an answer: the code block with a profile, or the whole text."""
    text = answer.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    blocks = [b for b in _FENCE.findall(text + "\n") if "schema" in b or "actions" in b]
    return max(blocks, key=len) if blocks else text.strip() + "\n"


def _remark(command: str) -> str:
    found = [text for pattern, text in _RISKS if pattern.search(command)]
    if _OUTPUT.search(command) and "?" not in command:
        found.append("switches an output")
    return ", ".join(found)


def _commands(profile: DeviceProfile) -> list[CommandInfo]:
    out = [
        CommandInfo("when connecting", c, _remark(c)) for c in profile.connection.get("init", [])
    ]
    for name, act in profile.actions.items():
        command = act.write if act.write is not None else str(act.query)
        out.append(CommandInfo(name, command, _remark(command)))
    for name, fmt in profile.transfer_formats.items():
        out += [CommandInfo(f"format {name}", c, _remark(c)) for c in fmt.get("commands", [])]
    return out


def review(answer: str, role: str | None = None) -> Review:
    """Check an answer (pasted text or file content). Never raises for a bad answer.

    Args:
        answer: Text from the AI, with or without a code block around the YAML.
        role: Expected role.
    """
    import yaml

    if len(answer) > MAX_CHARS:
        return Review("", problems=[f"the text is too long ({len(answer)} characters)"])
    result = Review(extract_yaml(answer))
    if not result.text.strip():
        result.problems.append("the text is empty")
        return result
    try:
        # aliases can blow up a small text to a gigantic structure
        for token in yaml.scan(result.text, Loader=yaml.SafeLoader):
            if isinstance(token, yaml.AliasToken | yaml.AnchorToken | yaml.TagToken):
                result.problems.append(
                    f"line {token.start_mark.line + 1}: anchors, aliases and tags are not allowed "
                    "(put texts with * or & in quotes)"
                )
                return result
        data = yaml.safe_load(result.text)
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        result.problems.append(f"YAML syntax error: {exc}")
        return result
    try:
        profile = parse_profile(data, "<answer>")
    except ProfileError as exc:
        result.problems += exc.problems
        return result
    result.profile = profile
    result.commands = _commands(profile)
    result.coverage = coverage(profile)
    _look_closer(result, profile, role)
    return result


def _look_closer(result: Review, profile: DeviceProfile, role: str | None) -> None:
    """Problems and warnings the schema does not know."""
    problems, warnings = result.problems, result.warnings
    if role is not None and profile.role != role:
        problems.append(f"the profile has the role '{profile.role}', expected '{role}'")
    if result.coverage is not None:
        problems += [f"required action '{a}' is missing" for a in result.coverage.missing_required]
    for c in result.commands:
        if _CONTROL.search(c.command):
            problems.append(f"{c.where}: line breaks or control characters in the command")
        if re.search(r"<[^<>]*>", c.command):
            problems.append(f"{c.where}: the template was not filled in: {c.command}")
    for text in (profile.id, profile.label):
        if "<" in text or _CONTROL.search(text) or len(text) > 80:
            problems.append(f"device: '{text[:80]}' is not a valid id or label")
    template = str(profile.connection.get("resource_template", "{host}"))
    if "{host}" not in template:
        warnings.append(
            f"the address you enter is not used: the profile always connects to {template}"
        )
    risky = [c for c in result.commands if c.remark and c.where not in ("set_output",)]
    warnings += [f"{c.where} ({c.command}): {c.remark}" for c in risky]
    unverified = [
        line.split("#")[0].strip()
        for line in result.text.splitlines()
        if "#" in line and "unverified" in line.split("#", 1)[1].lower()
    ]
    warnings += [f"marked as unverified: {text}" for text in unverified if text]
    for name, act in profile.actions.items():
        spec = act.value or {}
        if name.startswith("set_") and spec.get("type") in ("float", "int"):
            if spec.get("max") is None:
                warnings.append(f"{name}: no upper limit (max)")
            if not act.readback:
                warnings.append(f"{name}: no read-back, wrong values would not be noticed")

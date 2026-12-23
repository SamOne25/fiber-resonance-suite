"""Instrument roles and the actions the program needs from each role.

A device profile maps these action names to SCPI commands. **Required** actions must be
present, otherwise the profile cannot be used for its role. **Optional** actions enable extra
features; if one is missing, the corresponding control is disabled and the value is stored as
``not_supported`` in the metadata.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["ROLES", "RoleSpec"]


@dataclass(frozen=True)
class RoleSpec:
    """Actions of one role: name → short description."""

    name: str
    label: str
    required: dict[str, str]
    optional: dict[str, str]

    def all_actions(self) -> dict[str, str]:
        """Required and optional actions together."""
        return {**self.required, **self.optional}


_SCOPE_CONTROL = {
    "time_scale": "time per division",
    "time_position": "trigger position on the screen",
    "trigger_source": "trigger source",
    "trigger_level": "trigger level",
    "trigger_slope": "trigger slope",
    "trigger_mode": "trigger mode",
    "acquisition_mode": "acquisition mode",
    "averages": "number of averages",
    "channel_display": "channel on/off ({channel})",
    "channel_scale": "vertical scale ({channel})",
    "channel_offset": "vertical offset ({channel})",
    "channel_position": "vertical position ({channel})",
    "channel_coupling": "input coupling ({channel})",
}
"""Scope settings of the instrument control panel; measurements never change them (C5)."""

ROLES: dict[str, RoleSpec] = {
    "osa": RoleSpec(
        "osa",
        "Optical spectrum analyzer",
        required={
            "identify": "Read the identification (*IDN?)",
            "set_center_wavelength": "Set the centre wavelength",
            "set_span": "Set the wavelength span",
            "set_resolution": "Set the resolution bandwidth (RBW)",
            "set_sampling_points": "Set the number of points",
            "start_single_sweep": "Start one sweep",
            "wait_complete": "Wait until the sweep has finished",
            "read_axis": "Read start, stop and number of points of the trace",
            "read_trace": "Read the trace (power levels)",
        },
        optional={
            "clear_status": "Clear the status registers",
            "get_center_wavelength": "Read the centre wavelength",
            "get_span": "Read the span",
            "get_resolution": "Read the resolution bandwidth",
            "set_video_bandwidth": "Set the video bandwidth / integration",
            "get_video_bandwidth": "Read the video bandwidth",
            "get_sampling_points": "Read the number of points",
            "set_reference_level": "Set the reference level",
            "get_reference_level": "Read the reference level",
            "set_level_offset": "Set the level offset",
            "get_level_offset": "Read the level offset",
            "set_smoothing": "Set the smoothing",
            "get_smoothing": "Read the smoothing",
            "start_repeat_sweep": "Start continuous sweeping (live mode)",
            "stop_sweep": "Stop sweeping",
            "read_error": "Read the error queue",
            "read_event_status": "Read *ESR? (was the last command accepted?)",
        },
    ),
    "generator": RoleSpec(
        "generator",
        "Function generator",
        required={
            "identify": "Read the identification (*IDN?)",
            "set_frequency": "Set the frequency",
            "get_frequency": "Read the frequency",
        },
        optional={
            "set_pulse_width": "Set the pulse width",
            "get_pulse_width": "Read the pulse width",
            "set_amplitude": "Set the amplitude (Vpp)",
            "get_amplitude": "Read the amplitude",
            "set_offset": "Set the DC offset",
            "get_offset": "Read the DC offset",
            "set_output": "Switch the output on or off",
            "get_output": "Read the output state",
            "prepare_burst": "Bursts of a fixed number of pulses, repeated by the internal timer",
            "set_burst": "Switch the burst mode on or off",
            "get_burst": "Read whether the burst mode is on",
            "set_burst_cycles": "Set the number of pulses per burst",
            "get_burst_cycles": "Read the number of pulses per burst",
            "set_burst_period": "Set the time from burst to burst",
            "get_burst_period": "Read the time from burst to burst",
            "read_error": "Read the error queue",
            "read_event_status": "Read *ESR? (was the last command accepted?)",
        },
    ),
    "scope": RoleSpec(
        "scope",
        "Oscilloscope",
        required={
            "identify": "Read the identification (*IDN?)",
            "select_channel": "Select the channel for the data transfer",
            "read_curve": "Read the waveform data of the selected channel",
            "read_y_multiplier": "Volts per digitizing level",
            "read_y_zero": "Volt offset",
            "read_y_offset": "Offset in digitizing levels",
            "read_x_increment": "Time between two samples",
        },
        optional={
            "read_record_length": "Number of samples",
            "set_data_start": "First sample of the transfer",
            "set_data_stop": "Last sample of the transfer",
            "read_x_zero": "Time of the first sample relative to the trigger",
            "read_time_scale": "Horizontal scale (s/div)",
            "read_channel_scale": "Vertical scale of the selected channel (V/div)",
            "read_trigger_level": "Trigger level",
            "stop_acquisition": "Pause the acquisition (single-acquisition option)",
            "start_acquisition": "Resume the acquisition (single-acquisition option)",
            "run_continuous": "Acquire continuously (control panel)",
            "run_single": "Acquire once (control panel)",
            "force_trigger": "Force a trigger event (control panel)",
            "get_acquisition_state": "Is the acquisition running?",
            **{
                f"{verb}_{key}": f"{'Set' if verb == 'set' else 'Read'} the {label}"
                for key, label in _SCOPE_CONTROL.items()
                for verb in ("set", "get")
            },
            "read_error": "Read the error queue",
            "read_event_status": "Read *ESR? (was the last command accepted?)",
        },
    ),
    "manual": RoleSpec(
        "manual",
        "Manually operated device (e.g. lab power supply)",
        required={},
        optional={},
    ),
}

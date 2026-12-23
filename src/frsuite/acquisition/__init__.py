"""Measurement engine.

Runs every measurement mode (live, single sweep, frequency scan, parameter scan,
multi-frequency hop) in a worker thread as a measurement plan, writes every finished
sweep to a crash-safe journal and reports progress through plain callbacks.
This package never imports Qt.

Modules:

* :mod:`~frsuite.acquisition.plan` - measurement plans and steps.
* :mod:`~frsuite.acquisition.sequence` - several measurements one after another.
* :mod:`~frsuite.acquisition.engine` - the engine (pause, resume, stop, error handling).
* :mod:`~frsuite.acquisition.events` - events and the questions to the user.
* :mod:`~frsuite.acquisition.store` - journal, memory or no saving.
* :mod:`~frsuite.acquisition.recovery` - interrupted measurements.
"""

from frsuite.acquisition.demo import demo_instruments
from frsuite.acquisition.engine import Engine, EngineConfig, InstrumentSet, channels_from_roles
from frsuite.acquisition.events import AutoInteraction, ErrorDecision, Finished
from frsuite.acquisition.plan import (
    AdaptiveScanPlan,
    FrequencyScanPlan,
    HopPlan,
    LivePlan,
    ParameterScanPlan,
    ParamRow,
    PlanError,
    SingleSweepPlan,
)
from frsuite.acquisition.recovery import find_interrupted, load_plan, rescue

__all__ = [
    "AdaptiveScanPlan",
    "AutoInteraction",
    "Engine",
    "EngineConfig",
    "ErrorDecision",
    "Finished",
    "FrequencyScanPlan",
    "HopPlan",
    "InstrumentSet",
    "LivePlan",
    "ParamRow",
    "ParameterScanPlan",
    "PlanError",
    "SingleSweepPlan",
    "channels_from_roles",
    "demo_instruments",
    "find_interrupted",
    "load_plan",
    "rescue",
]

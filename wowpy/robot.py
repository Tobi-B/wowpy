"""What a robot is, independent of which robot it is (user story US-008).

A driver says what it *can do* rather than what it *is*: blocks, programs and
the editor ask for capabilities, never for a device name. The MiP is one
driver (:class:`wowpy.mip.MiP`); a simulated robot (US-009) is another.

Two layers live side by side on purpose:

* the **capabilities** here - the portable set, which is what generated
  programs are written against, so a program survives a change of robot;
* the device's **own command table** (``wowpy.protocol`` for the MiP), which
  keeps every opcode the hardware has. The capability layer sits next to that
  table, it does not replace it - the MiP's 106 sounds and its game modes are
  not something to throw away for the sake of portability.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Capability:
    """One thing a robot can do, and the methods that do it."""

    name: str
    label: str
    methods: tuple = ()
    readings: tuple = ()
    description: str = ""


#: Every capability this project knows about. A driver picks from these; it
#: does not invent names, or the editor could not reason about them.
CAPABILITIES = {c.name: c for c in (
    Capability("drive", "Fahren", methods=("drive", "drive_for", "stop"),
               description="Continuous driving under program control."),
    Capability("drive_timed", "Fahren auf Zeit", methods=("drive_forward", "drive_backward"),
               description="Drive at a speed for a fixed time."),
    Capability("turn", "Drehen", methods=("turn_left", "turn_right"),
               description="Turn in place by an angle."),
    Capability("drive_distance", "Strecke fahren", methods=("drive_distance",),
               description="Drive a measured distance, then turn."),
    Capability("chest_led", "Brust-LED", methods=("set_chest_led", "flash_chest_led"),
               description="A colour-settable light on the body."),
    Capability("head_leds", "Kopf-LEDs", methods=("set_head_leds",),
               description="Four separately switchable head lights."),
    Capability("sound", "Ton", methods=("play_sound", "set_volume"),
               description="Play built-in sounds and set the volume."),
    Capability("commands", "Gerätebefehle", methods=("execute",),
               description="Run a named command from the device's own table."),
    Capability("battery", "Akku", readings=("battery",),
               description="A battery level in percent."),
    Capability("orientation", "Lage", readings=("position",),
               description="Which way up the robot is."),
    Capability("odometer", "Wegstrecke", readings=("odometer",),
               description="Distance travelled."),
    Capability("distance", "Abstand", readings=("radar",),
               description="How close the nearest obstacle in front is."),
    Capability("gesture", "Gesten", readings=("gesture",),
               description="Hand gestures seen in front of the robot."),
    Capability("clap", "Klatschen", readings=("claps",),
               description="Claps heard."),
)}


#: Reverse indexes, so a piece of code can be read back into capabilities.
CAPABILITY_BY_METHOD = {m: c.name for c in CAPABILITIES.values() for m in c.methods}
CAPABILITY_BY_READING = {r: c.name for c in CAPABILITIES.values() for r in c.readings}


class MissingCapability(RuntimeError):
    """A program needs something the connected robot cannot do.

    Raised *before* anything is sent, so a program that cannot work does not
    half-run and leave the robot in some state nobody asked for.
    """

    def __init__(self, missing, robot_name="the robot"):
        self.missing = tuple(missing)
        self.robot_name = robot_name
        names = ", ".join(_label(m) for m in self.missing)
        what = "diese Fähigkeiten" if len(self.missing) > 1 else "diese Fähigkeit"
        super().__init__(f"{robot_name} kann das nicht: {names}. Das Programm braucht {what}.")


def _label(name):
    cap = CAPABILITIES.get(name)
    return f"{cap.label} ({name})" if cap else str(name)


@dataclass
class RobotInfo:
    """What the dashboard and the editor need to know about a connected robot."""

    name: str
    kind: str
    capabilities: tuple = field(default_factory=tuple)

    def as_dict(self):
        return {
            "name": self.name,
            "kind": self.kind,
            "capabilities": [
                {"name": n, "label": CAPABILITIES[n].label,
                 "methods": list(CAPABILITIES[n].methods),
                 "readings": list(CAPABILITIES[n].readings),
                 "description": CAPABILITIES[n].description}
                for n in self.capabilities if n in CAPABILITIES
            ],
        }


class Robot:
    """Base class for every driver.

    A subclass sets :attr:`kind` and :attr:`capabilities` and implements the
    methods those capabilities name. Nothing here talks to hardware.
    """

    #: Short name of the device type, e.g. "MiP". Not the instance's name.
    kind = "robot"

    #: Capability names from :data:`CAPABILITIES` that this driver provides.
    capabilities = frozenset()

    #: Human-readable name of this particular robot; drivers may overwrite it.
    robot_name = "robot"

    def has(self, capability):
        return capability in self.capabilities

    def missing(self, needed):
        """Which of ``needed`` this robot does not have, in the given order."""
        seen, out = set(), []
        for name in needed:
            if name not in self.capabilities and name not in seen:
                seen.add(name)
                out.append(name)
        return tuple(out)

    def require(self, *needed):
        """Raise :class:`MissingCapability` unless every capability is present."""
        flat = []
        for item in needed:
            flat.extend([item] if isinstance(item, str) else list(item))
        gaps = self.missing(flat)
        if gaps:
            raise MissingCapability(gaps, self.robot_name)

    def info(self):
        # Sorted so the dashboard and the editor get a stable order rather than
        # whatever the set happens to iterate as.
        return RobotInfo(self.robot_name, self.kind, tuple(sorted(self.capabilities)))

"""A simulated robot in a world you can look at (user story US-009).

``wowsim`` depends on ``wowpy``; nothing in ``wowpy`` depends on ``wowsim``.
That one-way arrow is what makes it a candidate to move into its own
repository once the robot interface has stopped changing.
"""

from .driver import Clock, SimDriver, SteppedClock
from .world import Body, Box, World, default_world

__all__ = ["Body", "Box", "Clock", "SimDriver", "SteppedClock", "World", "default_world"]

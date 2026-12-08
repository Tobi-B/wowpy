"""A simulated robot behind the ordinary robot interface (user story US-009).

From a program's point of view this is a robot like any other: it declares
capabilities, answers to the same method names, and says nothing about being
simulated. What it cannot honestly do - make a sound, report a battery - it
simply does not declare, rather than returning a plausible-looking zero.
"""

import asyncio
import time

from wowpy.robot import Robot

from .world import World, default_world

#: How finely the world is advanced while a movement command runs, in seconds.
TICK = 0.02


class Clock:
    """Real time: advance by however long actually passed, and wait."""

    stepped = False

    async def tick(self, world, seconds):
        end = time.monotonic() + seconds
        last = time.monotonic()
        while True:
            await asyncio.sleep(min(TICK, max(0.0, end - time.monotonic())))
            now = time.monotonic()
            world.step(now - last)
            last = now
            if now >= end:
                return


class SteppedClock:
    """Test time: advance by exactly what was asked, without waiting.

    The world then behaves identically every run, which real time cannot
    promise - and a program cannot tell the two apart.
    """

    stepped = True

    def __init__(self, slice_seconds=TICK):
        self.slice_seconds = float(slice_seconds)

    async def tick(self, world, seconds):
        remaining = float(seconds)
        while remaining > 1e-9:
            step = min(self.slice_seconds, remaining)
            world.step(step)
            remaining -= step
            # Yield so a stepped run can still be stopped, like a real one.
            await asyncio.sleep(0)


class SimDriver(Robot):
    """Drives a :class:`~wowsim.world.World`."""

    kind = "Simulation"

    #: No sound, no battery, no device command table, no gestures or claps:
    #: the world cannot provide them, so they are absent rather than faked.
    capabilities = frozenset({
        "drive", "drive_timed", "turn", "drive_distance",
        "chest_led", "head_leds",
        "orientation", "odometer", "distance",
    })

    def __init__(self, world=None, *, clock=None, name="Virtueller Roboter"):
        self.world = world if world is not None else default_world()
        self.clock = clock or Clock()
        self.robot_name = name
        self.on_notification = None
        self.on_send = None
        self.on_disconnect = None
        self.on_change = None          # called after every movement, for the viewer
        self._connected = True

    # -- connection (there is nothing to connect to, but callers ask) ------

    @property
    def is_connected(self):
        return self._connected

    async def connect(self):
        self._connected = True
        return self

    async def disconnect(self):
        self._connected = False
        if self.on_disconnect:
            self.on_disconnect()

    # -- internals ---------------------------------------------------------

    async def _advance(self, seconds):
        await self.clock.tick(self.world, seconds)
        if self.on_change:
            self.on_change(self.world)

    def _changed(self):
        if self.on_change:
            self.on_change(self.world)

    @staticmethod
    def _cm_per_second(speed):
        """MiP speed units (-32..32) as something the world can move at."""
        return float(speed) * 1.5

    @staticmethod
    def _degrees_per_second(turn):
        return float(turn) * 6.0

    # -- driving -----------------------------------------------------------

    async def drive(self, speed, turn=0):
        self.world.robot.speed = self._cm_per_second(speed)
        self.world.robot.turn_rate = self._degrees_per_second(turn)
        self._changed()

    async def drive_for(self, seconds, speed, turn=0, interval=TICK):
        """Drive for ``seconds``, then stop - even if cancelled.

        The ``finally`` matters as much here as on the real robot: a cancelled
        program must not leave the simulated robot rolling either, or Stop
        would look like it worked while the world kept moving.
        """
        try:
            await self.drive(speed, turn)
            await self._advance(max(0.0, float(seconds)))
        finally:
            await self.stop()

    async def drive_forward(self, speed, time_ms):
        await self.drive_for(float(time_ms) / 1000.0, speed)

    async def drive_backward(self, speed, time_ms):
        await self.drive_for(float(time_ms) / 1000.0, -float(speed))

    async def turn_left(self, degrees, speed=12):
        await self._turn(-abs(float(degrees)), speed)

    async def turn_right(self, degrees, speed=12):
        await self._turn(abs(float(degrees)), speed)

    async def _turn(self, degrees, speed):
        rate = max(1.0, self._degrees_per_second(max(1, abs(speed))))
        seconds = abs(degrees) / rate
        self.world.robot.speed = 0.0
        self.world.robot.turn_rate = rate if degrees >= 0 else -rate
        try:
            await self._advance(seconds)
        finally:
            self.world.robot.turn_rate = 0.0
            self._changed()

    async def drive_distance(self, distance_cm, turn_degrees=0):
        speed = 20 if distance_cm >= 0 else -20
        seconds = abs(float(distance_cm)) / abs(self._cm_per_second(speed))
        await self.drive_for(seconds, speed)
        if turn_degrees:
            await (self.turn_right(turn_degrees) if turn_degrees > 0
                   else self.turn_left(-turn_degrees))

    async def stop(self):
        self.world.robot.speed = 0.0
        self.world.robot.turn_rate = 0.0
        self._changed()

    # -- lights ------------------------------------------------------------

    async def set_chest_led(self, r, g, b):
        self.world.robot.chest_led = (int(r), int(g), int(b))
        self._changed()

    async def flash_chest_led(self, r, g, b, on_ms=500, off_ms=500):
        await self.set_chest_led(r, g, b)

    async def set_head_leds(self, led1, led2, led3, led4):
        self.world.robot.head_leds = (int(led1), int(led2), int(led3), int(led4))
        self._changed()

    # -- readings ----------------------------------------------------------

    async def read(self, reading):
        """Answer a sensor reading from the world.

        The robot answers for itself instead of the runtime knowing which
        opcode to send - which is what lets a robot with no opcodes at all
        feed the same sensor blocks.
        """
        body = self.world.robot
        if reading == "position":
            return "face down" if body.tipped else "upright"
        if reading in ("odometer", "odometer_cm"):
            return round(body.odometer, 1)
        if reading == "radar":
            clear = self.world.clearance()
            if clear < 10.0:
                return "object < 10 cm"
            if clear <= 30.0:
                return "object 10-30 cm"
            return "no object"
        if reading == "claps":
            return 0
        # battery, gesture: not declared, so nothing truthful can be said.
        return None

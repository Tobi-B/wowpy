"""The world a simulated robot drives around in (user story US-009).

Authoritative and headless: the world lives here, on the server, and the
browser only draws what it reports. Programs run server-side and read sensors
inside their own control flow (``while distance() != "frei"``), so a world in
the browser would put frame rate, tab focus and network timing inside that
loop - and none of it could be tested.

Distances are centimetres and angles are degrees, matching the units the MiP
protocol uses, so a number means the same thing in both worlds.
"""

import math
from dataclasses import dataclass, field

#: How close the robot's centre may come to a wall or a box, in cm.
ROBOT_RADIUS = 9.0

#: Resolution of the forward ray cast, in cm. Finer than the three classes the
#: reading is bucketed into, so the boundaries land where they should.
RAY_STEP = 0.5

#: Beyond this the ray reports nothing, in cm.
RAY_RANGE = 120.0


@dataclass(frozen=True)
class Box:
    """An axis-aligned obstacle, placed by its centre."""

    x: float
    y: float
    width: float = 20.0
    depth: float = 20.0
    height: float = 20.0
    colour: str = "#8899aa"
    name: str = "box"

    def contains(self, x, y, margin=0.0):
        return (abs(x - self.x) <= self.width / 2 + margin
                and abs(y - self.y) <= self.depth / 2 + margin)

    def as_dict(self):
        return {"x": self.x, "y": self.y, "width": self.width, "depth": self.depth,
                "height": self.height, "colour": self.colour, "name": self.name}


@dataclass
class Body:
    """Where the robot is and what it is doing."""

    x: float = 0.0
    y: float = 0.0
    heading: float = 0.0          # degrees, 0 = +y, growing clockwise
    speed: float = 0.0            # cm/s along the heading
    turn_rate: float = 0.0        # degrees/s, positive = clockwise
    odometer: float = 0.0         # cm actually travelled
    chest_led: tuple = (0, 255, 0)
    head_leds: tuple = (1, 1, 1, 1)
    tipped: bool = False
    bumps: int = 0

    def as_dict(self):
        return {"x": round(self.x, 2), "y": round(self.y, 2),
                "heading": round(self.heading, 2), "speed": round(self.speed, 2),
                "odometer": round(self.odometer, 1),
                "chest_led": list(self.chest_led), "head_leds": list(self.head_leds),
                "tipped": self.tipped, "bumps": self.bumps}


class World:
    """A floor with obstacles, and one robot on it.

    Stepped by :meth:`step` with an explicit ``dt``; who supplies that - a
    clock or a test - is the only difference between the two time modes, which
    is what keeps a program unable to tell them apart.
    """

    def __init__(self, obstacles=(), size=(200.0, 200.0), start=(0.0, 0.0, 0.0),
                 name="Spielwiese"):
        self.name = name
        self.size = (float(size[0]), float(size[1]))
        self.obstacles = list(obstacles)
        self._start = tuple(float(v) for v in start)
        self.robot = Body()
        self.elapsed = 0.0
        self.reset()

    # -- lifecycle ---------------------------------------------------------

    def reset(self):
        """Put everything back exactly as it started, odometer included."""
        x, y, heading = self._start
        self.robot = Body(x=x, y=y, heading=heading)
        self.elapsed = 0.0

    # -- geometry ----------------------------------------------------------

    @staticmethod
    def _unit(heading):
        rad = math.radians(heading)
        return math.sin(rad), math.cos(rad)

    def _half(self):
        return self.size[0] / 2, self.size[1] / 2

    def blocked(self, x, y):
        """Would the robot's body overlap a wall or a box at ``(x, y)``?"""
        hx, hy = self._half()
        if not (-hx + ROBOT_RADIUS <= x <= hx - ROBOT_RADIUS):
            return True
        if not (-hy + ROBOT_RADIUS <= y <= hy - ROBOT_RADIUS):
            return True
        return any(box.contains(x, y, ROBOT_RADIUS) for box in self.obstacles)

    def clearance(self):
        """Free distance straight ahead in cm, from the robot's front.

        Marched rather than solved: the shapes are few and the step is finer
        than the three buckets the reading ends up in, so precision here would
        buy nothing a program could use.
        """
        dx, dy = self._unit(self.robot.heading)
        travelled = 0.0
        while travelled < RAY_RANGE:
            travelled += RAY_STEP
            x = self.robot.x + dx * (ROBOT_RADIUS + travelled)
            y = self.robot.y + dy * (ROBOT_RADIUS + travelled)
            hx, hy = self._half()
            if not (-hx <= x <= hx and -hy <= y <= hy):
                return travelled
            if any(box.contains(x, y) for box in self.obstacles):
                return travelled
        return RAY_RANGE

    # -- time --------------------------------------------------------------

    def step(self, dt):
        """Advance the world by ``dt`` seconds."""
        dt = max(0.0, float(dt))
        if dt == 0.0:
            return
        self.elapsed += dt
        body = self.robot
        body.heading = (body.heading + body.turn_rate * dt) % 360.0

        distance = body.speed * dt
        if distance == 0.0:
            return
        dx, dy = self._unit(body.heading)
        nx, ny = body.x + dx * distance, body.y + dy * distance
        if self.blocked(nx, ny):
            # Stop at the obstacle. The odometer counts what the wheels
            # actually carried the robot, not what the program asked for.
            body.speed = 0.0
            body.bumps += 1
            return
        body.x, body.y = nx, ny
        body.odometer += abs(distance)

    # -- reporting ---------------------------------------------------------

    def snapshot(self):
        """Everything the viewer needs to draw a frame."""
        return {
            "name": self.name,
            "size": list(self.size),
            "obstacles": [b.as_dict() for b in self.obstacles],
            "robot": self.robot.as_dict(),
            "clearance": round(self.clearance(), 1),
            "elapsed": round(self.elapsed, 2),
        }


def default_world():
    """The world the dashboard offers when nothing else is chosen."""
    return World(
        obstacles=[
            Box(x=0, y=60, width=30, depth=20, colour="#c0564f", name="Kiste"),
            Box(x=-55, y=-20, width=20, depth=60, colour="#4f86c0", name="Mauer"),
            Box(x=50, y=10, width=24, depth=24, colour="#c0a44f", name="Block"),
        ],
        size=(200.0, 200.0),
        start=(0.0, -60.0, 0.0),
    )

"""The simulated robot and the world it drives in (US-009)."""

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from wowpy.dashboard import server
from wowpy.program import Program
from wowpy.robot import MissingCapability
from wowsim import Box, SimDriver, SteppedClock, World

HEADER = "import asyncio\n\n"


def run(coro):
    return asyncio.run(coro)


def world_with_obstacle_ahead(gap=50.0):
    """A robot at the origin facing +y, with a wall ``gap`` cm in front of it."""
    return World(obstacles=[Box(x=0, y=0, width=200, depth=10)],
                 size=(400.0, 400.0),
                 start=(0.0, -(gap + 5.0 + 9.0), 0.0))


def sim(world=None, gap=50.0):
    return SimDriver(world if world is not None else world_with_obstacle_ahead(gap),
                     clock=SteppedClock())


# -- the world runs without a browser ---------------------------------------

def test_driving_moves_the_robot_with_no_browser_involved():
    bot = sim(World(size=(400.0, 400.0)))
    run(bot.drive_distance(20))
    assert bot.world.robot.y == pytest.approx(20, abs=1.0)
    assert bot.world.robot.x == pytest.approx(0, abs=0.01)


def test_stepped_time_is_deterministic():
    def once():
        bot = sim(World(size=(400.0, 400.0)))

        async def go():
            await bot.drive_for(0.5, 20)
            await bot.turn_right(90)
            await bot.drive_for(0.3, 20)
            return [await bot.read("odometer"), await bot.read("radar")]
        readings = run(go())
        body = bot.world.robot
        return (round(body.x, 6), round(body.y, 6), round(body.heading, 6), tuple(readings))

    assert once() == once()


def test_real_time_tracks_the_clock():
    bot = SimDriver(World(size=(400.0, 400.0)))      # the real-time clock
    started = time.monotonic()
    run(bot.drive_for(0.4, 10))
    assert 0.3 <= time.monotonic() - started <= 1.2


def test_the_two_clocks_agree_on_where_the_robot_ends_up():
    """A program must not be able to tell the modes apart."""
    stepped = sim(World(size=(400.0, 400.0)))
    live = SimDriver(World(size=(400.0, 400.0)))
    run(stepped.drive_for(0.4, 20))
    run(live.drive_for(0.4, 20))
    assert stepped.world.robot.y == pytest.approx(live.world.robot.y, rel=0.2)


# -- driving, turning, bumping ----------------------------------------------

def test_turning_changes_the_heading_but_not_the_place():
    bot = sim(World(size=(400.0, 400.0)))
    before = (bot.world.robot.x, bot.world.robot.y)
    run(bot.turn_right(90))
    assert bot.world.robot.heading == pytest.approx(90, abs=2.0)
    assert (bot.world.robot.x, bot.world.robot.y) == before


def test_turning_left_and_right_go_opposite_ways():
    left, right = sim(World(size=(400.0, 400.0))), sim(World(size=(400.0, 400.0)))
    run(left.turn_left(90))
    run(right.turn_right(90))
    assert left.world.robot.heading == pytest.approx(270, abs=2.0)
    assert right.world.robot.heading == pytest.approx(90, abs=2.0)


def test_an_obstacle_stops_the_robot():
    bot = sim(gap=20.0)
    start_y = bot.world.robot.y
    run(bot.drive_for(5.0, 20))              # far more than the gap
    assert bot.world.robot.bumps >= 1
    assert bot.world.robot.y - start_y < 25.0       # did not pass through


def test_the_odometer_counts_what_was_travelled_not_what_was_asked():
    bot = sim(gap=15.0)
    run(bot.drive_distance(200))
    odometer = run(bot.read("odometer"))
    assert odometer < 30.0, odometer       # stopped at the wall long before 200


def test_the_odometer_measures_an_unobstructed_drive():
    bot = sim(World(size=(400.0, 400.0)))
    run(bot.drive_distance(40))
    assert run(bot.read("odometer")) == pytest.approx(40, abs=2.0)


def test_the_robot_cannot_leave_the_floor():
    bot = sim(World(size=(60.0, 60.0)))
    run(bot.drive_for(10.0, 32))
    assert abs(bot.world.robot.y) <= 30.0


# -- sensors read the world --------------------------------------------------

def test_distance_reports_the_three_classes_as_the_robot_approaches():
    bot = sim(gap=50.0)
    assert run(bot.read("radar")) == "no object"
    run(bot.drive_distance(25))
    assert run(bot.read("radar")) == "object 10-30 cm"
    run(bot.drive_distance(17))
    assert run(bot.read("radar")) == "object < 10 cm"


def test_distance_offers_no_centimetre_figure():
    """More precision than the real sensor would let unrunnable programs be written."""
    bot = sim(gap=22.0)
    assert run(bot.read("radar")) in ("no object", "object 10-30 cm", "object < 10 cm")


def test_the_simulated_robot_has_no_battery():
    bot = sim()
    assert "battery" not in bot.capabilities
    assert run(bot.read("battery")) is None


def test_it_does_not_claim_sound_or_a_command_table():
    bot = sim()
    for absent in ("sound", "commands", "gesture", "clap", "battery"):
        assert absent not in bot.capabilities, absent


def test_orientation_is_upright_while_it_stands():
    assert run(sim().read("position")) == "upright"


# -- it is just another robot ------------------------------------------------

def test_a_program_written_for_the_mip_runs_in_the_world():
    bot = sim(World(size=(400.0, 400.0)))
    code = HEADER + (
        "CAPABILITIES = ('chest_led', 'drive')\n\n"
        "async def main(robot):\n"
        "    await robot.set_chest_led(255, 0, 0)\n"
        "    await robot.drive_for(0.3, 20)\n")
    run(Program(bot).run(code))
    assert bot.world.robot.chest_led == (255, 0, 0)
    assert bot.world.robot.y > 0


def test_a_program_needing_sound_is_refused_by_the_simulated_robot():
    bot = sim()
    code = "CAPABILITIES = ('sound',)\n\nasync def main(robot):\n    await robot.play_sound(1)\n"
    with pytest.raises(MissingCapability) as e:
        run(Program(bot).run(code))
    assert "sound" in str(e.value)


def test_sensor_blocks_read_the_world_through_the_program():
    bot = sim(gap=12.0)
    code = HEADER + (
        "CAPABILITIES = ('distance',)\n\n"
        "async def main(robot):\n"
        "    global seen\n"
        "    seen = await sensors.radar()\n")
    ns_seen = {}

    async def go():
        prog = Program(bot)
        namespace = prog.namespace()
        namespace["seen"] = None
        compiled = compile(code, "<t>", "exec")
        exec(compiled, namespace)
        await namespace["main"](bot)
        ns_seen["value"] = namespace["seen"]
    run(go())
    assert ns_seen["value"] == "object 10-30 cm"


def test_stopping_halts_the_robot_in_the_world():
    bot = sim(World(size=(400.0, 400.0)))

    async def go():
        await bot.drive(20, 0)
        assert bot.world.robot.speed != 0
        await bot.stop()
    run(go())
    assert bot.world.robot.speed == 0.0
    assert bot.world.robot.turn_rate == 0.0


def test_a_cancelled_drive_still_stops_the_robot():
    """Stop must not look like it worked while the world keeps moving."""
    bot = sim(World(size=(400.0, 400.0)))

    async def go():
        task = asyncio.ensure_future(bot.drive_for(5.0, 20))
        await asyncio.sleep(0)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    run(go())
    assert bot.world.robot.speed == 0.0


# -- resetting ---------------------------------------------------------------

def test_reset_puts_everything_back():
    bot = sim(World(size=(400.0, 400.0), start=(1.0, 2.0, 30.0)))
    run(bot.drive_distance(25))
    bot.world.reset()
    body = bot.world.robot
    assert (body.x, body.y, body.heading) == (1.0, 2.0, 30.0)
    assert body.odometer == 0.0
    assert body.bumps == 0


# -- what the viewer is given ------------------------------------------------

def test_the_snapshot_carries_everything_needed_to_draw_a_frame():
    bot = sim()
    snap = bot.world.snapshot()
    assert set(snap) >= {"name", "size", "obstacles", "robot", "clearance"}
    assert snap["robot"]["chest_led"] == [0, 255, 0]
    assert snap["obstacles"] and "colour" in snap["obstacles"][0]


def test_the_snapshot_follows_the_robot():
    bot = sim(World(size=(400.0, 400.0)))
    run(bot.drive_distance(20))
    assert bot.world.snapshot()["robot"]["y"] == pytest.approx(20, abs=1.5)


# -- the dashboard treats it as a device -------------------------------------

@pytest.fixture
def dash():
    with TestClient(server.app) as c:
        yield c
        c.post("/api/disconnect")


@pytest.fixture
def in_world(dash):
    r = dash.post("/api/connect", json={"address": server.SIM_ADDRESS, "name": server.SIM_NAME})
    assert r.status_code == 200 and r.json()["state"] == "connected"
    return dash


def start_blocks(*body):
    """A workspace with one start hat and ``body`` chained inside it."""
    chain = None
    for block in reversed(body):
        block = dict(block)
        if chain is not None:
            block["next"] = {"block": chain}
        chain = block
    return {"blocks": {"blocks": [
        {"type": "mip_on_start", "id": "hat",
         "inputs": {"BODY": {"block": chain}} if chain else {}}]}}


def finished(client, timeout=5.0):
    """Wait for the running program to end; /api/program/run only starts it."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.get("/api/program/state").json()
        if state["state"] != "running":
            return state
        time.sleep(0.05)
    raise AssertionError("program did not finish")


def test_the_world_is_offered_in_the_scan_list(dash):
    devices = dash.post("/api/scan", params={"timeout": 0.1}).json()
    assert any(d["address"] == server.SIM_ADDRESS for d in devices)


def test_connecting_reports_a_simulation_not_a_mip(in_world):
    info = in_world.get("/api/capabilities").json()["robot"]
    assert info["kind"] == "Simulation" and info["name"] == server.SIM_NAME


def test_it_advertises_only_what_it_can_really_do(in_world):
    info = in_world.get("/api/capabilities").json()["robot"]
    caps = {c["name"] if isinstance(c, dict) else c for c in info["capabilities"]}
    assert caps == {"chest_led", "distance", "drive", "drive_distance", "drive_timed",
                    "head_leds", "odometer", "orientation", "turn"}


def test_the_viewer_is_served_a_frame(in_world):
    world = in_world.get("/api/world").json()["world"]
    assert world["robot"]["y"] == -60.0 and len(world["obstacles"]) == 3


def test_no_frame_is_served_while_nothing_is_connected(dash):
    assert dash.get("/api/world").json()["world"] is None


def test_a_program_drives_the_robot_in_the_world(in_world):
    r = in_world.post("/api/program/run", json={"workspace": start_blocks(
        {"type": "mip_chest_led", "id": "b1", "fields": {"COLOUR": "#ff00ff"}},
        {"type": "mip_drive_distance", "id": "b2", "fields": {"DIST": 30, "TURN": 0}})})
    assert r.status_code == 200, r.text
    assert finished(in_world)["error"] is None
    body = server.hub.sim.world.robot
    assert body.chest_led == (255, 0, 255)
    assert body.y == pytest.approx(-30, abs=2.0)


def test_a_program_that_needs_sound_is_refused_before_anything_moves(in_world):
    before = server.hub.sim.world.robot.y
    r = in_world.post("/api/program/run", json={"workspace": start_blocks(
        {"type": "mip_play_sound", "id": "b1", "fields": {"INDEX": 3}},
        {"type": "mip_drive_distance", "id": "b2", "fields": {"DIST": 30, "TURN": 0}})})
    assert r.status_code == 422 and "Ton" in r.json()["detail"]
    assert server.hub.sim.world.robot.y == before


def test_a_saved_sound_block_does_not_block_an_unrelated_program(in_world):
    """The workspace may hold blocks this robot cannot run, as long as the
    program does not call them (the bug that the simulator found)."""
    r = in_world.post("/api/program/run", json={"workspace": start_blocks(
        {"type": "mip_drive_distance", "id": "b2", "fields": {"DIST": 20, "TURN": 0}})})
    assert r.status_code == 200, r.text
    assert finished(in_world)["error"] is None


def test_resetting_puts_the_robot_back(in_world):
    in_world.post("/api/program/run", json={"workspace": start_blocks(
        {"type": "mip_drive_distance", "id": "b1", "fields": {"DIST": 25, "TURN": 0}})})
    finished(in_world)
    world = in_world.post("/api/world/reset").json()["world"]
    assert world["robot"]["y"] == -60.0 and world["robot"]["odometer"] == 0.0


def test_status_is_filled_from_the_world_not_from_opcodes(in_world):
    status = in_world.get("/api/state").json()["status"]
    assert status["position"] == 2                   # upright
    assert "battery" not in status                   # it has no battery to report
    assert status["chest_led"] == [0, 255, 0]


def test_an_opcode_command_is_refused_for_a_robot_without_a_command_table(in_world):
    r = in_world.post("/api/command", json={"name": "Stop"})
    assert r.status_code == 422, r.text


# -- the chart offers only lanes this robot can fill -------------------------

def test_every_chart_lane_names_the_capability_it_needs(dash):
    from wowpy.robot import CAPABILITIES
    lanes = dash.get("/api/sensors").json()["sensors"]
    assert lanes and all(lane["capability"] in CAPABILITIES for lane in lanes)


def test_the_battery_lane_belongs_to_a_robot_that_has_a_battery(in_world):
    lanes = {l["key"]: l["capability"] for l in in_world.get("/api/sensors").json()["sensors"]}
    caps = {c["name"] for c in in_world.get("/api/capabilities").json()["robot"]["capabilities"]}
    assert lanes["battery"] not in caps          # so the page drops that lane
    assert lanes["odometer"] in caps             # and keeps the ones it can fill


def test_stop_halts_the_robot_in_the_world(in_world):
    in_world.post("/api/program/run", json={"workspace": start_blocks(
        {"type": "mip_drive_distance", "id": "b1", "fields": {"DIST": 150, "TURN": 0}})})
    in_world.post("/api/program/stop")
    finished(in_world)
    assert server.hub.sim.world.robot.speed == 0.0

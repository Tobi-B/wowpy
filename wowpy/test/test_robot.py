"""The robot interface and the capability model (US-008)."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from wowpy import codegen, protocol as p
from wowpy.blocks import capability_of
from wowpy.blockcode import validate, warnings as code_warnings
from wowpy.dashboard import server
from wowpy.mip import MiP
from wowpy.mock import MOCK_ADDRESS, MockClient
from wowpy.program import Program
from wowpy.robot import CAPABILITIES, MissingCapability, Robot
from wowpy.storage import Store

HEADER = "import asyncio\n\n"


def run(coro):
    return asyncio.run(coro)


async def _connected():
    mock = MockClient()
    mip = MiP(None, client=mock)
    await mip.connect()
    return mip, mock


def sent(mock, opcode=None):
    return [w for w in mock.writes if opcode is None or w[0] == opcode]


def blk(type_, id_, fields=None, next_=None):
    out = {"type": type_, "id": id_, "fields": fields or {}}
    if next_:
        out["next"] = {"block": next_}
    return out


def ws(*top):
    return {"blocks": {"blocks": list(top)}}


def start(body):
    return {"type": "mip_on_start", "id": "h", "fields": {},
            "inputs": {"BODY": {"block": body}}}


class Minimal(Robot):
    """A robot that can drive and nothing else."""

    kind = "Minimal"
    robot_name = "Minimal"
    capabilities = frozenset({"drive"})


# -- the interface ----------------------------------------------------------

def test_the_mip_declares_what_it_can_do():
    mip = MiP(None, client=MockClient())
    for name in ("drive", "chest_led", "sound", "distance", "orientation"):
        assert mip.has(name), name
    assert mip.kind == "MiP"


def test_every_declared_capability_is_a_known_one():
    """A driver picks from the table; it does not invent names."""
    mip = MiP(None, client=MockClient())
    assert set(mip.capabilities) <= set(CAPABILITIES)


def test_a_capability_the_robot_lacks_is_absent():
    bot = Minimal()
    assert not bot.has("battery")
    assert "battery" not in bot.info().as_dict()["capabilities"][0]["name"]


def test_missing_reports_the_gaps_in_order():
    assert Minimal().missing(["drive", "sound", "battery", "sound"]) == ("sound", "battery")


def test_require_names_the_robot_and_the_capability():
    with pytest.raises(MissingCapability) as e:
        Minimal().require("drive", "sound")
    assert "Minimal" in str(e.value)
    assert "sound" in str(e.value)
    assert e.value.missing == ("sound",)


def test_require_passes_when_everything_is_there():
    Minimal().require("drive")          # no raise


def test_info_is_stable_in_order():
    names = [c["name"] for c in MiP(None, client=MockClient()).info().as_dict()["capabilities"]]
    assert names == sorted(names)


# -- blocks declare what they need -----------------------------------------

def test_each_robot_block_names_its_capability():
    assert capability_of("mip_chest_led") == "chest_led"
    assert capability_of("mip_play_sound") == "sound"
    assert capability_of("mip_drive_for") == "drive"
    assert capability_of("mip_radar") == "distance"


def test_blocks_that_need_nothing_say_so():
    """Literals, control flow and the start hat do not touch the robot."""
    for t in ("mip_wait", "mip_forever", "mip_on_start", "mip_position_name"):
        assert capability_of(t) is None, t


def test_device_specific_blocks_need_a_command_table():
    for t in ("mip_get_up", "mip_game_mode", "mip_sleep", "mip_reset_odometer"):
        assert capability_of(t) == "commands", t


# -- generated programs carry their requirements ---------------------------

def test_the_generated_program_takes_a_robot():
    code = codegen.generate(ws(start(blk("mip_stop", "s"))))
    assert "async def main(robot):" in code
    assert "await robot.stop()" in code
    assert "mip." not in code


def test_a_program_records_what_it_needs():
    code = codegen.generate(ws(start(
        blk("mip_chest_led", "a", {"COLOUR": "#ff0000"},
            next_=blk("mip_play_sound", "b", {"INDEX": 3})))))
    assert codegen.declared_capabilities(code) == ("chest_led", "sound")


def test_an_empty_program_needs_nothing():
    assert codegen.declared_capabilities(codegen.generate(ws())) == ()


def test_requirements_can_be_read_without_running_the_program():
    code = codegen.generate(ws(start(blk("mip_stop", "s"))))
    assert codegen.declared_capabilities(code) == ("drive",)


def test_code_from_before_this_story_declares_nothing():
    """No CAPABILITIES line means we do not know - not that it needs nothing."""
    assert codegen.declared_capabilities("async def main(mip):\n    pass\n") == ()


# -- a block the program never calls costs it nothing ----------------------

def _two_blocks():
    """One block that needs sound, one that needs only the chest LED."""
    return [
        {"name": "Siren", "params": [],
         "workspace": {"blocks": {"blocks": [blk("mip_play_sound", "s1", {"INDEX": 3})]}}},
        {"name": "Blink", "params": [],
         "workspace": {"blocks": {"blocks": [blk("mip_chest_led", "c1", {"COLOUR": "#ff0000"})]}}},
    ]


def test_an_unused_custom_block_does_not_add_its_capability():
    """Every defined block is emitted (US-005); only a called one is required.

    Otherwise a robot without sound would refuse every program in a workspace
    that merely *has* a sound block saved.
    """
    code = codegen.generate(ws(start(blk("Blink", "u1"))), _two_blocks())
    assert "async def siren(" in code          # still emitted, callable by name
    assert codegen.declared_capabilities(code) == ("chest_led",)


def test_a_called_custom_block_does_add_its_capability():
    code = codegen.generate(ws(start(blk("Siren", "u1"))), _two_blocks())
    assert codegen.declared_capabilities(code) == ("sound",)


def test_capabilities_reach_through_a_block_that_calls_a_block():
    siren, blink = _two_blocks()
    nesting = {"name": "Both", "params": [],
               "workspace": {"blocks": {"blocks": [
                   blk("Siren", "n1", next_=blk("Blink", "n2"))]}}}
    code = codegen.generate(ws(start(blk("Both", "u1"))), [siren, blink, nesting])
    assert codegen.declared_capabilities(code) == ("chest_led", "sound")


def test_one_block_reports_only_what_it_needs_itself():
    siren, blink = _two_blocks()
    assert codegen.capabilities_of(blink, [siren]) == ("chest_led",)
    assert codegen.capabilities_of(siren, [blink]) == ("sound",)


# -- the old robot name keeps working --------------------------------------

def test_a_body_written_against_mip_still_runs():
    """The alias exists so stored hand-written blocks do not break (US-005)."""
    async def go():
        mip, mock = await _connected()
        code = HEADER + ("async def main(robot):\n"
                         "    await mip.set_chest_led(1, 2, 3)\n")
        await Program(mip).run(code)
        return mock
    mock = run(go())
    assert sent(mock, p.CMD_SET_CHEST_LED) == [bytes([p.CMD_SET_CHEST_LED, 1, 2, 3])]


def test_both_names_reach_the_same_robot():
    async def go():
        mip, mock = await _connected()
        code = HEADER + ("async def main(robot):\n"
                         "    await robot.stop()\n"
                         "    await mip.stop()\n")
        await Program(mip).run(code)
        return mock
    mock = run(go())
    assert len(sent(mock, p.CMD_STOP)) == 2


def test_a_hand_written_body_using_mip_validates():
    assert validate("await mip.stop()", []) == "await mip.stop()"


def test_a_hand_written_body_using_robot_validates():
    assert validate("await robot.stop()", []) == "await robot.stop()"


def test_using_the_old_name_warns():
    assert code_warnings("await mip.stop()")
    assert "robot" in code_warnings("await mip.stop()")[0]


def test_using_the_new_name_does_not_warn():
    assert code_warnings("await robot.stop()") == []


# -- a missing capability is refused before anything moves ------------------

def test_a_program_is_refused_when_the_robot_cannot_do_it():
    class Deaf(MiP):
        capabilities = frozenset(MiP.capabilities) - {"sound"}

    async def go():
        mock = MockClient()
        mip = Deaf(None, client=mock)
        await mip.connect()
        before = len(mock.writes)
        code = "CAPABILITIES = ('sound',)\n\nasync def main(robot):\n    await robot.play_sound(3)\n"
        with pytest.raises(MissingCapability) as e:
            await Program(mip).run(code)
        return e.value, len(mock.writes) - before
    error, written = run(go())
    assert "sound" in str(error)
    assert written == 0           # refused before a single command went out


def test_a_robot_that_can_do_it_is_not_refused():
    async def go():
        mip, mock = await _connected()
        code = "CAPABILITIES = ('sound',)\n\nasync def main(robot):\n    await robot.play_sound(3)\n"
        await Program(mip).run(code)
        return mock
    assert sent(run(go()), p.CMD_PLAY_SOUND)


def test_a_robot_without_the_capability_model_is_let_through():
    """Better to fail at the offending command than to refuse the unknown."""
    class Old:
        on_notification = None

        async def stop(self):
            pass

    prog = Program(Old())
    prog.require_capabilities(("sound",))     # no raise


# -- saved blocks record their capabilities ---------------------------------

def test_saving_a_block_records_its_capabilities(tmp_path):
    store = Store(tmp_path)
    saved = store.save_block({
        "name": "Warn", "colour": 330, "params": [],
        "workspace": ws(blk("mip_chest_led", "a", {"COLOUR": "#ff0000"},
                            next_=blk("mip_play_sound", "b", {"INDEX": 3})))})
    assert saved["capabilities"] == ["chest_led", "sound"]
    on_disk = json.loads((tmp_path / "blocks" / "warn.json").read_text(encoding="utf-8"))
    assert on_disk["capabilities"] == ["chest_led", "sound"]


def test_a_block_inherits_what_its_nested_blocks_need(tmp_path):
    store = Store(tmp_path)
    store.save_block({"name": "Inner", "colour": 330, "params": [],
                      "workspace": ws(blk("mip_play_sound", "a", {"INDEX": 1}))})
    outer = store.save_block({
        "name": "Outer", "colour": 330, "params": [],
        "workspace": ws(blk("mip_chest_led", "c", {"COLOUR": "#00ff00"},
                            next_=blk("Inner", "i")))})
    assert outer["capabilities"] == ["chest_led", "sound"]


def test_a_python_block_records_what_its_code_calls(tmp_path):
    saved = Store(tmp_path).save_block({
        "name": "Hand", "colour": 330, "params": [], "mode": "python",
        "code": "await robot.set_chest_led(1, 2, 3)\nawait robot.play_sound(2)"})
    assert saved["capabilities"] == ["chest_led", "sound"]


def test_a_python_block_written_with_the_old_name_is_read_too(tmp_path):
    saved = Store(tmp_path).save_block({
        "name": "Hand", "colour": 330, "params": [], "mode": "python",
        "code": "await mip.play_sound(2)"})
    assert saved["capabilities"] == ["sound"]


def test_sensor_readings_count_as_capabilities(tmp_path):
    saved = Store(tmp_path).save_block({
        "name": "Watch", "colour": 330, "params": [], "mode": "python",
        "code": "level = await sensors.battery()\nawait asyncio.sleep(0)"})
    assert saved["capabilities"] == ["battery"]


def test_reading_code_is_a_reading_not_a_proof():
    """Reaching the robot through a variable is not seen - and that is known."""
    assert codegen.capabilities_in_code("r = robot\nawait r.play_sound(1)") == ()


# -- the dashboard ----------------------------------------------------------

@pytest.fixture
def client():
    with TestClient(server.app) as c:
        yield c
        c.post("/api/disconnect")


def test_capabilities_are_served_without_a_robot(client):
    data = client.get("/api/capabilities").json()
    assert data["robot"] is None
    assert {c["name"] for c in data["all"]} == set(CAPABILITIES)


def test_a_connected_robot_reports_its_capabilities(client):
    client.post("/api/connect", json={"address": MOCK_ADDRESS, "name": "Mock MiP"})
    robot = client.get("/api/capabilities").json()["robot"]
    assert robot["kind"] == "MiP"
    assert "drive" in [c["name"] for c in robot["capabilities"]]


def test_the_device_keeps_its_own_full_command_table(client):
    """The capability layer sits next to the opcode table, it does not replace it."""
    data = client.get("/api/commands").json()
    names = [c["name"] for c in data["commands"]]
    for expected in ("Play sound", "Set game mode", "Get status", "Flash chest LED"):
        assert expected in names
    # the full 1..106 sound range, not a portable subset
    sound = next(c for c in data["commands"] if c["name"] == "Play sound")
    assert sound["params"][0]["max"] == 106


def test_saving_a_python_block_warns_about_the_old_name(client, tmp_path, monkeypatch):
    monkeypatch.setattr(server.hub, "store", Store(tmp_path))
    r = client.post("/api/blocks/custom", json={
        "name": "Hand", "colour": 330, "params": [], "mode": "python",
        "code": "await mip.stop()", "create": True})
    assert r.status_code == 200
    assert r.json()["warnings"]


def test_checking_code_reports_the_same_warning(client):
    r = client.post("/api/blocks/check", json={"code": "await mip.stop()", "params": []})
    assert r.status_code == 200 and r.json()["warnings"]

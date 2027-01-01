"""RomM TV's requests, against a stand-in for the window. Run: python tests/test_romm_remote.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import romm_remote


class Window:
    def __init__(self, mode):
        self.mode, self.saved, self.missing, self.mouse_back, self.is_busy, self.stuck = mode, None, {}, None, False, False

    def current_mode(self): return self.mode
    def busy(self): return self.is_busy
    def missing_driver(self, name): return self.missing.get(name)
    def remember(self, name): self.saved = name
    def left_in_mouse(self, previous): self.mouse_back = previous
    def players(self): return 1
    def pads(self): return ["pair"]

    def switch(self, name):
        if not self.stuck:
            self.mode = name


MODES = ["Switch 1", "Switch 2", "PS5", "Xbox", "Wii", "Wii Real", "Mouse"]
running = {42}


def setup(mode="PS5"):
    folder, w = tempfile.mkdtemp(), Window(mode)
    r = romm_remote.RommRemote(folder, w, MODES, "1", alive=lambda pid: pid in running)

    def ask(id_, mode, pid=42):
        with open(os.path.join(folder, "romm-request.json"), "w") as f:
            json.dump({"id": id_, "mode": mode, "pid": pid}, f)
        r.poll()
        return status()

    def done():
        os.remove(os.path.join(folder, "romm-request.json"))
        r.poll()

    def status():
        with open(os.path.join(folder, "romm-status.json")) as f:
            return json.load(f)
    return folder, w, r, ask, done, status


# Menus, a Switch game, menus again, a Wii game, then closed: back to your own mode
folder, w, r, ask, done, status = setup("PS5")
r.poll(); assert w.mode == "PS5" and status()["mode"] == "PS5" and status()["request"] is None
assert ask("a", "Xbox")["ok"] and w.mode == "Xbox" and w.saved == "PS5"
s = ask("b", "Switch 1"); assert w.mode == "Switch 1" and s["request"] == "b" and s["mode"] == "Switch 1"
ask("c", "Xbox"); ask("d", "Wii Real"); assert w.mode == "Wii Real" and w.saved == "PS5"
done(); assert w.mode == "PS5" and w.saved is None and status()["request"] is None

# Who holds what
assert status()["pads"] == ["pair"]
assert [romm_remote.kind(p) for p in ([0x2067, 0x2066], [0x2067], [0x2066], [0x2069], [0x2073], [0])] == ["pair", "left", "right", "pro", "gamecube", "pro"]

# RomM TV crashed: the file stays, but its process is gone
ask("e", "Switch 1"); running.clear(); r.poll(); assert w.mode == "PS5"; running.add(42)

# A mode picked by hand isn't fought over, and is the one to go back to
ask("f", "Xbox"); w.mode = "Switch 2"; r.poll(); assert w.mode == "Switch 2"
ask("g", "Switch 1"); assert w.mode == "Switch 1"
done(); assert w.mode == "Switch 2"
ask("h", "Xbox"); w.mode = "PS5"; done(); assert w.mode == "PS5"

# Mouse mode turned on during a game stays on
ask("i", "Switch 1"); w.mode = "Mouse"; done(); assert w.mode == "Mouse" and w.mouse_back == "PS5"
ask("j", "Xbox"); assert w.mode == "Xbox"; done(); assert w.mode == "Xbox"  # nothing better known

# A missing driver is said, never asked about
folder, w, r, ask, done, status = setup("PS5"); w.missing["Xbox"] = "WinUHid"
s = ask("k", "Xbox"); assert not s["ok"] and "WinUHid" in s["error"] and w.mode == "PS5" and s["request"] == "k"
s = ask("l", "Switch 1"); assert s["ok"] and s["error"] == ""
done(); assert w.mode == "PS5"
w.stuck = True; assert not ask("m", "Wii Real")["ok"]; w.stuck = False

# Nonsense is ignored; a half-written file changes nothing; busy waits
folder, w, r, ask, done, status = setup("PS5")
ask("n", "Mouse"); assert w.mode == "PS5"
ask("o", "Xbox"); open(os.path.join(folder, "romm-request.json"), "w").write("{"); r.poll(); assert w.mode == "Xbox"
w.is_busy = True; ask("p", "Switch 1"); assert w.mode == "Xbox"; w.is_busy = False; r.poll(); assert w.mode == "Switch 1"
r.close(); assert not os.path.exists(os.path.join(folder, "romm-status.json"))
assert romm_remote.process_alive(os.getpid())
print("RomM TV link: all checks passed")

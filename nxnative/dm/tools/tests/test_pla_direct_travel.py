"""Source-backed travel overlay and actual Lua 5.3 branch regressions."""
import importlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
PROFILE = TOOLS.parent / "games/01001F5010DFA000"
sys.path[:0] = [str(PROFILE)]
mod = importlib.import_module("patch_direct_travel")
base = importlib.import_module("patch_definitive_scripts")


class Guards(unittest.TestCase):
    def test_unknown_sources_are_rejected(self):
        for path in mod.SOURCE_SHA256:
            with self.subTest(path=path), self.assertRaises(ValueError):
                mod.verify(path, b"unknown")


def trigger_rows(data):
    f = base._FlatBuffer(data)
    def field(t, i):
        try:
            return f.field(t, i)
        except ValueError:
            return None
    def string(t, i):
        offset = field(t, i)
        return f.string(f.target(offset)) if offset else ""
    def number(t, i):
        offset = field(t, i)
        return struct.unpack_from("<Q", data, offset)[0] if offset else 0
    def vector(t, i):
        offset = field(t, i)
        return [f.target(e) for e in f.vector(f.target(offset))] if offset else []
    rows = []
    for row in vector(f.u32(0), 0):
        trigger = f.target(f.field(row, 0))
        rows.append({
            "trigger": [number(trigger, 0), *[string(trigger, n) for n in (2, 3, 4)]],
            "conditions": [[number(t, 0), number(t, 1), *[string(t, n) for n in (2, 3, 4)]]
                           for t in vector(row, 1)],
            "actions": [[number(t, 0), [f.string(s) for s in vector(t, 1)]]
                        for t in vector(row, 2)],
        })
    return rows


@unittest.skipUnless(os.environ.get("PLA_ROMFS"), "set PLA_ROMFS to extracted PLA 1.1.1")
class SourceBacked(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["PLA_ROMFS"])
        cls.original = {n: (cls.root / n).read_bytes() for n in mod.SOURCE_SHA256}
        cls.output = mod.build_overlays(cls.root)

    def test_original_report_and_trigger_routes_preserved(self):
        old = trigger_rows(self.original[mod.TRIGGERS])
        new = trigger_rows(self.output[mod.TRIGGERS])
        self.assertEqual(new[:159], old)
        self.assertEqual(len(new), 178)
        report = new[159]
        self.assertEqual(report["trigger"], old[104]["trigger"])
        self.assertEqual(report["conditions"], [[0x43c4820f12b5385c, 0xb763cbe88b6f844f,
                                                 "[EvScriptResult]", "4", ""]])
        # Merely opening/canceling the map cannot clear captures or snapshot fields.
        self.assertEqual(report["actions"], [[0xda71107bf9807c04, [mod.FIELD_TRAVEL_MARKER]]])
        stock_departures = [row for row in old if row["trigger"][0] == mod.WORLD_DEPARTURE_EVENT]
        self.assertEqual(len(stock_departures), 18)
        for original, direct in zip(stock_departures, new[160:], strict=True):
            self.assertEqual(direct["trigger"], [mod.DIRECT_DEPARTURE_EVENT, "", "", ""])
            self.assertEqual(direct["conditions"], original["conditions"])
            snapshot = [mod.FIELD_SNAPSHOT, [""]]
            expected = original["actions"] if snapshot in original["actions"] else [snapshot] + original["actions"]
            self.assertEqual(direct["actions"], expected)
            self.assertEqual(direct["actions"].count(snapshot), 1)
            self.assertEqual(direct["actions"][-1], original["actions"][-1])
            self.assertNotEqual(direct["conditions"][0][3], "")
        # All old objects remain byte exact, including every Village and fast-travel route.
        self.assertEqual(self.original[mod.TRIGGERS][0x298:],
                         self.output[mod.TRIGGERS][0x2e8:len(self.original[mod.TRIGGERS])+80])
        h, old_lua = mod.lua.read(self.original[mod.SCRIPT])
        _, new_lua = mod.lua.read(self.output[mod.SCRIPT])
        new_lua.p[71] = old_lua.p[71]
        self.assertEqual(mod.lua.write(h, new_lua), self.original[mod.SCRIPT])

    def test_only_added_report_route_marks_field_departure(self):
        rows = trigger_rows(self.output[mod.TRIGGERS])
        marked = [(index, command, args) for index, row in enumerate(rows)
                  for command, args in row["actions"]
                  if mod.FIELD_TRAVEL_MARKER in args]
        self.assertEqual(marked, [(159, 0xda71107bf9807c04, ["PLA_DE_FieldTravel"])])
        self.assertEqual(len(mod.FIELD_TRAVEL_MARKER.encode()), 18)

    def test_new_label_exists_in_every_language_and_old_records_survive(self):
        for language in mod.LANGUAGES:
            dat, tbl = mod.message_paths(language)
            before = self.original[dat]
            after = self.output[dat]
            count = struct.unpack_from("<H", before, 2)[0]
            with self.subTest(language=language):
                names = base._message_labels(self.original[tbl])
                self.assertEqual(base._message_labels(self.output[tbl]), names[:-1] + [mod.LABEL] + names[-1:])
                self.assertEqual(base._read_message(after, count), mod.TEXT + chr(0))
                for i in range(count):
                    self.assertEqual(base._read_message(before, i), base._read_message(after, i))
                    self.assertEqual(before[26+i*8:28+i*8], after[26+i*8:28+i*8])
                self.assertEqual(struct.unpack_from("<I", after, 4)[0], len(after)-16)

    @unittest.skipUnless(os.environ.get("PLA_LUA53"), "set PLA_LUA53 for actual bytecode execution")
    def test_actual_lua_stock_branches_story_gate_and_travel_result(self):
        dist = TOOLS.parents[2] / "dist" / "direct-travel-tests"
        dist.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(dir=dist) as directory:
                stage = Path(directory)
                for name, data in (("stock", self.original[mod.SCRIPT]), ("patched", self.output[mod.SCRIPT])):
                    h, root = mod.lua.read(data)
                    q = root.p[71]
                    (stage / (name + ".blua")).write_bytes(mod.lua.write(h[:-1] + bytes([len(q.upvalues)]), q))
                harness = stage / "test.lua"
                harness.write_text(LUA_HARNESS)
                run = subprocess.run([os.environ["PLA_LUA53"], str(harness), str(stage)],
                                     capture_output=True, text=True, check=True)
                self.assertIn("travel branches passed", run.stdout)
        finally:
            dist.rmdir()


LUA_HARNESS = r'''
local function run(name, story, choice, rank, progress)
  local f=assert(loadfile(arg[1].."/"..name..".blua", "b"))
  local menu, messages, calls = {}, {}, {}
  local message={
    ChrMsg=function(target, text) table.insert(messages,text) end,
    ContextMenuAdd=function(id,text) table.insert(menu,{id,text}) end,
    ContextMenuStart=function() return choice end,
    MsgClose=function() table.insert(calls,"close") end,
    ExtraMsgLoad=function() table.insert(calls,"extra-load") end,
    ExtraMsgLoadWait=function() end,
    ChrMsgExtra=function(target,bank,text) table.insert(messages,text) end,
    ExtraMsgUnload=function() table.insert(calls,"extra-unload") end,
  }
  local env={FnvHash64={new=function(x)return x end},Global={GetSaveSystem=function()
    return {EventWork=function()return {GetEventWork=function(_,key)
      if key=="WPHA_STORY" then return story end
      assert(key=="WSYS_U_RANK");return rank
    end}end}
  end}}
  debug.setupvalue(f,1,{MessageCommand=message,_FnvHash={FnvHash_Impl_={_new=function(x)return x end}}})
  debug.setupvalue(f,2,env)
  debug.setupvalue(f,3,{PlannerCommandUtility={plc_GetZukanProgressValue=function()return progress end}})
  local self={m_targetID="professor",MakeEventResult=function(_,n)return "result:"..n end,
              FinishEventStay=function()return "stay" end}
  return f(self),menu,table.concat(messages,"|"),table.concat(calls,"|")
end
for _,story in ipairs({100,13999,14000,26199,26200,26201,100000}) do
  for _,rank in ipairs({0,5}) do
    for _,progress in ipairs({99,100}) do
      for _,choice in ipairs({999,1,0}) do
        local a,am,at,ac=run("stock",story,choice,rank,progress)
        local b,bm,bt,bc=run("patched",story,choice,rank,progress)
        assert(a==b and at==bt and ac==bc,"stock branch changed")
        local allowed=story>=14000 and story~=26200
        assert(#bm==(allowed and 4 or 3))
        if allowed then
          assert(bm[3][1]==4 and bm[3][2]=="msg_event_result_travel")
          table.remove(bm,3)
        end
        for i,v in ipairs(am) do assert(v[1]==bm[i][1] and v[2]==bm[i][2]) end
      end
    end
  end
end
local result,menu,messages,calls=run("patched",100000,4,5,100)
assert(result=="result:4" and #menu==4)
assert(messages=="msg_event_result_30", "travel must not promise a village return")
assert(calls=="close")
print("travel branches passed")
'''


if __name__ == "__main__":
    unittest.main()

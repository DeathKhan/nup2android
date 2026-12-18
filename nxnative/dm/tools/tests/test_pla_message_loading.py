"""Execute the Medi message-resource lifetime regression with real Lua5.3."""
import copy
import importlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROFILE = Path(__file__).resolve().parents[2] / "games/01001F5010DFA000"
sys.path.insert(0, str(PROFILE))
patcher = importlib.import_module("patch_event_skip")
lua = importlib.import_module("lua53io")
ROMFS = Path(os.environ["PLA_ROMFS"]) if os.environ.get("PLA_ROMFS") else None
LUA53 = Path(os.environ["PLA_LUA53"]) if os.environ.get("PLA_LUA53") else None
DIST = Path(__file__).resolve().parents[4] / "dist"

HARNESS = r'''
local dir = assert(arg[1])
local function scenario(candidate, skip, readyInitially)
  local state = {ready=readyInitially or false, unloaded=false, queued=false, polls=0}
  local mod, env = {}, { _G = {coroutine = coroutine} }
  mod.CommonCommand = {s_scriptObjectHandle={IsSkip=function() return skip end}}
  env.CommonCommand = {IsLoadedMessageResource=function(key)
    assert(key=="ItemEvent"); state.polls=state.polls+1; return state.ready
  end}
  env.FnvHash64 = {new=function(value) return value end}
  mod._FnvHash = {FnvHash_Impl_={_new=function(value) return value end}}
  local wait = assert(loadfile(dir.."/"..(candidate and "candidate-wait" or "original-wait")..".luac"))
  debug.setupvalue(wait,1,env);debug.setupvalue(wait,2,mod)
  mod.MessageCommand = {
    ExtraMsgLoad=function(key,path) assert(key=="ItemEvent" and path=="script/fld_item.dat");state.queued=true end,
    ExtraMsgLoadWait=wait,
    WordSetItemName=function() end, SysMsgExtra=function() end, MsgClose=function() end,
    ExtraMsgUnload=function(key)
      assert(state.queued and key=="ItemEvent")
      assert(state.ready, "UNLOAD_WHILE_PENDING")
      state.unloaded=true
    end
  }
  mod.ItemCommand = {IsAddItem=function(item,count) assert(item==466 and count==1); return false end}
  local reward=assert(loadfile(dir.."/item-reward.luac"))
  debug.setupvalue(reward,1,mod);debug.setupvalue(reward,2,env)
  local co=coroutine.create(function() return reward(466,1) end)
  local ok,value=coroutine.resume(co)
  if not candidate and skip and not readyInitially then
    assert(not ok and tostring(value):find("UNLOAD_WHILE_PENDING"))
    print("original skipped duplicate Gracidea: unload reached before resource ready (reproduced)")
    return
  end
  assert(ok,value)
  if not readyInitially then
    assert(coroutine.status(co)=="suspended" and not state.unloaded)
    for i=1,4 do ok,value=coroutine.resume(co);assert(ok,value);assert(coroutine.status(co)=="suspended" and not state.unloaded) end
    state.ready=true
    ok,value=coroutine.resume(co);assert(ok,value)
  end
  assert(coroutine.status(co)=="dead" and value==false and state.unloaded)
  print((candidate and "candidate" or "original").." skip="..tostring(skip).." ready="..tostring(readyInitially)..": waits, then duplicate rejection unloads safely")
end
scenario(false,true,false)
scenario(false,false,false)
scenario(true,true,false)
scenario(true,false,false)
scenario(true,true,true)
'''


@unittest.skipUnless(ROMFS is not None and ROMFS.is_dir(), "set PLA_ROMFS for message lifetime validation")
class MessageReadiness(unittest.TestCase):
    def test_exact_wait_guard_and_all_selected_script_variants(self):
        assert ROMFS is not None
        _, scenes = patcher.patch_event_list((ROMFS / patcher.EVENT_LIST).read_bytes())
        matches = 0
        for scene in scenes:
            _, root = lua.read((ROMFS / patcher.SCRIPTS / (scene.lower() + ".blua")).read_bytes())
            before = copy.deepcopy(root)
            count = patcher.patch_resource_readiness(root)
            matches += count
            changed = [(a, b) for (_, a), (_, b) in zip(lua.walk(before), lua.walk(root)) if a.code != b.code]
            self.assertEqual(len(changed), count)
            for original, patched in changed:
                self.assertEqual([i for i, (a, b) in enumerate(zip(original.code, patched.code)) if a != b], [12])
                self.assertEqual(original.k, patched.k)
                self.assertEqual(original.upvalues, patched.upvalues)
                self.assertEqual(original.p, patched.p)  # this leaf has no children
                with self.assertRaisesRegex(ValueError, "message-resource wait"):
                    patcher.patch_resource_readiness(patched)
        self.assertEqual(matches, 121)

    @unittest.skipUnless(LUA53 is not None and LUA53.is_file(), "set PLA_LUA53 for real Lua5.3 execution")
    def test_medi_duplicate_reward_waits_before_unload_even_when_skipping(self):
        assert ROMFS is not None and LUA53 is not None
        source = (ROMFS / patcher.SCRIPTS / "ev_sub116_0010.blua").read_bytes()
        header, original = lua.read(source)
        patched_data, _ = patcher.patch_choices(source)
        _, patched = lua.read(patched_data)
        self.assertEqual(patcher.signature(original.p[171]), patcher.signature(patched.p[171]))
        DIST.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="medi-message-wait-", dir=DIST) as tmp:
            output = Path(tmp)
            for name, proto in (("original-wait", original.p[187]), ("candidate-wait", patched.p[187]), ("item-reward", original.p[171])):
                proto.upvalues = [(0, 0), (0, 0)]
                (output / (name + ".luac")).write_bytes(lua.write(header[:-1] + bytes([2]), proto))
            (output / "harness.lua").write_text(HARNESS)
            result = subprocess.run([str(LUA53), str(output / "harness.lua"), str(output)], capture_output=True, text=True, check=True)
            self.assertIn("unload reached before resource ready (reproduced)", result.stdout)
            self.assertEqual(result.stdout.count("unloads safely"), 4)


if __name__ == "__main__":
    unittest.main()

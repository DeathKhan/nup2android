"""Validate authored fade recovery when Plus is pressed after the last FadeIn."""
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

HARNESS = r"""
local dir=assert(arg[1])
local function run(candidate,actions,skipBefore)
  local variant=candidate and 'candidate' or 'original'
  local controller={m_isFadeIn=false,m_isFadeOut=false}
  local skip=skipBefore or false
  local black=skip
  local recovering=false
  local calls={inward=0,outward=0}
  local mod={FadeCommand={}}
  local manager={
    RequestIn=function(self,frames) black=false;calls.inward=calls.inward+1 end,
    RequestOut=function(self,...) black=true;calls.outward=calls.outward+1 end
  }
  local env={Global={GetFadeManager=function() return manager end}}
  local function load(name)
    local f=assert(loadfile(dir..'/'..variant..'-'..name..'.luac'))
    if name=='fadein' or name=='fadeout' then
      debug.setupvalue(f,1,mod);debug.setupvalue(f,2,env)
      debug.setupvalue(f,3,{Boot={__cast=function(v) return v end}})
    elseif name=='recover' then debug.setupvalue(f,1,mod) end
    return f
  end
  controller.RegisterFadeIn=load('registerin')
  controller.RegisterFadeOut=load('registerout')
  mod.FadeCommand.s_scriptObjectHandle={
    IsSkip=function() return skip and not recovering end,
    GetScriptSkipController=function() return controller end
  }
  mod.FadeCommand.FadeIn=load('fadein')
  mod.FadeCommand.FadeOut=load('fadeout')
  mod.FadeCommand.FadeWait=function() end
  mod.FadeCommand.GetFadeInfo=function() return {type=1,disp=0,start=0,['end']=1} end
  for _,action in ipairs(actions) do
    if action=='in' then mod.FadeCommand.FadeIn(nil,8)
    else mod.FadeCommand.FadeOut(nil,8) end
  end
  if skipBefore then
    assert(calls.inward==0 and calls.outward==0, 'skip must not issue native fades')
  else
    local ins,outs=0,0
    for _,action in ipairs(actions) do if action=='in' then ins=ins+1 else outs=outs+1 end end
    assert(calls.inward==ins and calls.outward==outs, 'normal native requests unchanged')
  end
  skip=true;black=true -- native Plus fade bypasses the Lua helpers
  recovering=true -- stock RecoverSkip ignores skip while restoring state
  local priorIn=calls.inward
  load('recover')(controller)
  local expectedVisible=(candidate or skipBefore) and actions[#actions]=='in'
  assert(black~=expectedVisible, 'latest authored fade intent must survive late Plus')
  assert(calls.inward==priorIn+(expectedVisible and 1 or 0))
  print(variant..' '..table.concat(actions,',')..' early='..tostring(skipBefore)..' black='..tostring(black))
end
run(false,{'in'},false) -- original Medi late skip leaves black: regression reproduced
run(true,{'in'},false)
run(true,{'in','out'},false) -- keep authored outgoing transition black
run(true,{'out','in'},false) -- later visible state wins
run(true,{'in'},true) -- existing skip behavior unchanged
run(true,{'in','out'},true)
"""



COMBINED_HARNESS = r"""
local dir=assert(arg[1])
local function check(v,m) assert(v,m) end
local function fixture()
  local s={skip=false,visible=true,phase='authored',calls={}}
  local h={m_ignoreSkip=false}
  function h:IsSkip() return s.skip and not self.m_ignoreSkip end
  local controller={m_isFadeIn=false,m_isFadeOut=false}
  function h:GetScriptSkipController() return controller end
  local mod={FadeCommand={s_scriptObjectHandle=h},MessageCommand={s_scriptObjectHandle=h},CommonCommand={s_scriptObjectHandle=h}}
  local function request(kind,...)
    if s.failure==s.phase then error('fade failure '..s.phase) end
    s.calls[#s.calls+1]={kind,...};s.visible=kind=='in' or kind=='typed-in'
  end
  local fm={
    RequestIn=function(_,...) request('in',...) end,
    RequestInType=function(_,...) request('typed-in',...) end,
    RequestOut=function(_,...) request('out',...) end
  }
  local mm={}
  function mm:IsClosedMessageWindow() return true end
  function mm:IsMessageWindowLoud() return false end
  function mm:__haxe_export_GetFieldMessageWindow() return nil end
  function mm:CloseMessageWindow() end
  function mm:GetContextmenu() return s.menu end
  function mm:CreateContextMenu()
    local menu={ended=false,items={}}
    function menu:SetContextMenuItem(i,text) if s.failure=='add' then error('add failure') end;self.items[i]=text end
    function menu:__haxe_export_SetContextMenuItemExternalResource(_,i,text) self:SetContextMenuItem(i,text) end
    function menu:ShowContextMenu() check(not h:IsSkip(),'menu skip not suspended');s.shown=true end
    function menu:IsEndContextMenu() return self.ended end
    function menu:GetContextMenuResult() if s.failure=='result' then error('result failure') end;return self.result end
    s.menu=menu
  end
  local env=setmetatable({Global={GetFadeManager=function() return fm end,
    GetFieldMessageWindowManager=function() return mm end},
    FnvHash64={new=function(x)return x end,GetEmptyString=function()return '' end}}, {__index=_G})
  env.EventPSel={CallEvent=function()check(s.visible,'native app hidden');s.app=true end}
  env.Global.GetSaveSystem=function()return{EventWork=function()return{GetEventWork=function()return 30000 end}end}end
  mod._FnvHash={FnvHash_Impl_={_new=function(x)return x end}}
  mod.FieldObjectCommand={LoadEffectKillAll=function()end}
  mod.MessageCommand.ChrMsg=function()end
  mod.MessageCommand.ExtraMsgUnloadAll=function()end
  local function load(name,kind)
    local f=assert(loadfile(dir..'/'..name..'.luac'))
    if kind=='fade' then
      debug.setupvalue(f,1,mod);debug.setupvalue(f,2,env)
      debug.setupvalue(f,3,{Boot={__cast=function(v)return v end}})
    elseif kind=='recover' then debug.setupvalue(f,1,mod)
    elseif kind~='register' then debug.setupvalue(f,1,mod);debug.setupvalue(f,2,env) end
    return f
  end
  controller.RegisterFadeIn=load('registerin','register')
  controller.RegisterFadeOut=load('registerout','register')
  controller.RecoverFade=load('recover','recover')
  controller.Recover=load('recovery','register')
  h.m_scriptSkipController=controller
  h.RecoverSkip=load('recover-skip','register')
  function controller:RecoverMessage() end
  function controller:RecoverBgm() end
  mod.FadeCommand.FadeIn=load('fadein','fade')
  mod.FadeCommand.FadeOut=load('fadeout','fade')
  mod.FadeCommand.GetFadeInfo=function() return {type=0,disp=0,start=0,['end']=1} end
  mod.FadeCommand.FadeWait=function()
    if s.failure=='wait' then error('wait failure') end
    if s.yieldWait then coroutine.yield('fade-wait') end
  end
  mod.MessageCommand.MsgClose=function()end
  mod.MessageCommand.ContextMenuAdd=load('add')
  mod.MessageCommand.ContextMenuStart=load('start')
  s.h,s.controller,s.mod=h,controller,mod
  s.native=load('native')
  s.afterevent=load('afterevent')
  s.finalize=load('finalize','recover')
  function s:authored(intent)
    self.intent=intent
    if intent=='in' then mod.FadeCommand.FadeIn(nil,8) else mod.FadeCommand.FadeOut(nil,8) end
    check(self.calls[#self.calls][intent=='in' and 2 or 6]==8,'authored fade duration changed')
  end
  function s:flags()
    check(controller.m_isFadeIn==(self.intent=='in') and controller.m_isFadeOut==(self.intent=='out'),
      'temporary presentation overwrote authored '..self.intent)
  end
  function s:finish()
    self.phase='finalize'
    if self.skip then h.m_ignoreSkip=true;controller:RecoverFade();h.m_ignoreSkip=false end
    check(self.visible==(self.intent=='in'),'wrong final visibility')
    self:flags()
  end
  return s
end
local function resume(co)
  local ok,value=coroutine.resume(co);check(ok,value);return value
end
local passed=0
local function case(name,fn) fn();passed=passed+1;print('PASS '..name) end
for _,intent in ipairs({'in','out'}) do
 for _,skip in ipairs({false,true}) do
  case('actual choice repeated '..intent..' skip='..tostring(skip),function()
    local s=fixture();s:authored(intent);s.skip=skip;if skip then s.visible=false end
    for count=1,2 do
      s.phase='reveal';s.menu=nil
      s.mod.MessageCommand.ContextMenuAdd('Travel',4);s:flags()
      local result
      local co=coroutine.create(function()result=s.mod.MessageCommand.ContextMenuStart(false,1,0)end)
      resume(co);check(coroutine.status(co)=='suspended','choice selected itself')
      s:flags();if skip then check(s.visible,'choice not visible')end
      s.menu.result=4;s.menu.ended=true;s.phase='black'
      resume(co);check(coroutine.status(co)=='dead' and result==4,'answer clobbered')
      check(not s.h.m_ignoreSkip and not s.h.__definitive_choice_pause_v1)
      s:flags();if skip then check(not s.visible,'skip invariant not restored')end
    end
    s:finish()
  end)
 end
 case('actual native app and nested RecoverFade '..intent,function()
   local s=fixture();s:authored(intent);s.skip=true;s.visible=false;s.phase='reveal'
   local co=coroutine.create(s.native);resume(co)
   check(s.app and s.visible and coroutine.status(co)=='suspended')
   s:flags();s.phase='black';resume(co)
   check(coroutine.status(co)=='dead' and not s.h.m_ignoreSkip and not s.visible)
   s:flags();s:finish()
 end)
 for _,failure in ipairs({'reveal','black','wait','add','result'}) do
  case('error cleanup '..intent..' '..failure,function()
   local s=fixture();s:authored(intent);s.skip=true;s.visible=false;s.phase='reveal'
   if failure=='reveal' or failure=='wait' or failure=='add' then s.failure=failure end
   local ok,err=pcall(function()
     s.mod.MessageCommand.ContextMenuAdd('Travel',4)
     s.menu.ended=true;s.menu.result=4;s.phase='black';s.failure=failure
     s.mod.MessageCommand.ContextMenuStart(false,1,0)
   end)
   check(not ok and tostring(err):find('failure'),'error swallowed')
   check(not s.h.m_ignoreSkip and not s.h.__definitive_choice_pause_v1,'error leaked skip suspension')
   s:flags()
  end)
 end
 case('fade waits remain yieldable '..intent,function()
   local s=fixture();s:authored(intent);s.skip=true;s.visible=false;s.phase='reveal';s.yieldWait=true
   local co=coroutine.create(s.native)
   local waits=0
   while coroutine.status(co)~='dead' do
     local value=resume(co);if value=='fade-wait' then waits=waits+1 end
     check(waits<8,'unbounded fade wait')
   end
   check(waits>=2 and s.app,'fade wait lost')
   s:flags();s.yieldWait=false;s:finish()
 end)
end

for _,skip in ipairs({false,true}) do
 case('actual AdvResult no authored fade skip='..tostring(skip),function()
   local s=fixture();s.skip=skip;s.visible=not skip
   local event={m_targetID='professor',m_scriptObjectHandle=s.h,
     MakeEventResult=function(_,value)return value end}
   local result
   local co=coroutine.create(function()result=s.afterevent(event)end)
   resume(co);check(coroutine.status(co)=='suspended' and s.menu.items.msg_event_result_travel==4,'travel not explicitly offered')
   check(s.visible,'actual report menu must be visible')
   s.menu.result=4;s.menu.ended=true;resume(co)
   check(coroutine.status(co)=='dead' and result==4,'actual MakeEventResult4 changed')
   s.finalize(event)
   check(s.visible,'actual no-fade report finalized black')
   check(s.controller.m_isFadeIn==skip and not s.controller.m_isFadeOut,'no-Plus intent changed')
 end)
end
case('choice visible fallback yields to later authored out',function()
 local s=fixture();s.skip=true;s.visible=false
 s.mod.MessageCommand.ContextMenuAdd('Travel',4)
 s.menu.result=4;s.menu.ended=true;s.mod.MessageCommand.ContextMenuStart(false,1,0)
 check(s.controller.m_isFadeIn and not s.controller.m_isFadeOut,'missing choice continuation default')
 s.mod.FadeCommand.FadeOut(nil,11)
 s.finalize({m_scriptObjectHandle=s.h})
 check(not s.visible and s.controller.m_isFadeOut and not s.controller.m_isFadeIn,'later authored out ignored')
end)
case('late Plus at already visible unset-intent choice',function()
 local s=fixture()
 s.mod.MessageCommand.ContextMenuAdd('Travel',4)
 local co=coroutine.create(function()return s.mod.MessageCommand.ContextMenuStart(false,1,0)end)
 resume(co);check(coroutine.status(co)=='suspended')
 s.skip=true;s.visible=false;s.menu.result=4;s.menu.ended=true
 check(resume(co)==4,'late Plus changed answer')
 s.finalize({m_scriptObjectHandle=s.h})
 check(s.visible and s.controller.m_isFadeIn and not s.controller.m_isFadeOut,'late Plus missing visible continuation')
end)
case('no choice leaves unset intent unchanged',function()
 local s=fixture();s.skip=true;s.visible=false
 s.finalize({m_scriptObjectHandle=s.h})
 check(not s.visible and not s.controller.m_isFadeIn and not s.controller.m_isFadeOut,'blanket default introduced')
end)
print('COMBINED '..passed..' passed')
"""

@unittest.skipUnless(ROMFS is not None and ROMFS.is_dir(), "set PLA_ROMFS for authored fade validation")
class SkipFadeRecovery(unittest.TestCase):
    def test_guarded_fade_helpers_for_all_selected_scripts(self):
        assert ROMFS is not None
        _, scenes = patcher.patch_event_list((ROMFS / patcher.EVENT_LIST).read_bytes())
        changed_count = 0
        for scene in scenes:
            _, root = lua.read((ROMFS / patcher.SCRIPTS / (scene.lower() + ".blua")).read_bytes())
            before = copy.deepcopy(root)
            registers = [proto for _, proto in lua.walk(root)
                         if {value for tag, value in proto.k if tag in (4, 20)}
                         == {b"m_isFadeIn", b"m_isFadeOut"} and len(proto.code) == 3]
            self.assertEqual(len(registers), 2)
            for register in registers:
                self.assertEqual(register.np, 1)
                self.assertEqual(register.code[-1], patcher._abc(38, 0, 1, 0))
                writes = {}
                for word in register.code[:2]:
                    self.assertEqual(word & 63, 10)  # SETTABLE on self
                    self.assertEqual((word >> 6) & 255, 0)
                    key = register.k[((word >> 23) & 511) - 256]
                    value = register.k[((word >> 14) & 511) - 256]
                    self.assertEqual(value[0], 1)
                    writes[key[1]] = value[1]
                self.assertIn(writes, ({b"m_isFadeIn": 1, b"m_isFadeOut": 0},
                                       {b"m_isFadeIn": 0, b"m_isFadeOut": 1}))
            self.assertEqual(patcher.patch_fade_tracking(root), 2)
            changed = [(a, b) for (_, a), (_, b) in zip(lua.walk(before), lua.walk(root)) if a.code != b.code]
            self.assertEqual(len(changed), 2)
            changed_count += len(changed)
            for original, candidate in changed:
                self.assertEqual(len(original.code), len(candidate.code))
                self.assertEqual(original.k, candidate.k)
                self.assertEqual(original.upvalues, candidate.upvalues)
                self.assertEqual(original.stack, candidate.stack)
                start = 0 if original.np == 2 else 6
                self.assertEqual(original.code[:start], candidate.code[:start])
                self.assertEqual(original.code[start + 12:], candidate.code[start + 12:])
                with self.assertRaisesRegex(ValueError, "fade recovery helper"):
                    patcher.patch_fade_tracking(candidate)
        self.assertEqual(changed_count, 1598)

    @unittest.skipUnless(LUA53 is not None and LUA53.is_file(), "set PLA_LUA53 for real Lua5.3 execution")
    def test_actual_choice_wrappers_preserve_authored_fade_intent(self):
        assert ROMFS is not None and LUA53 is not None
        travel = importlib.import_module("patch_direct_travel")
        header, root = lua.read(travel.patch_report(
            (ROMFS / patcher.SCRIPTS / "advresult.blua").read_bytes()))
        functions = {"afterevent": root.p[71], "finalize": root.p[45],
                     "recover-skip": root.p[105], "recovery": root.p[272]}
        for _, proto in lua.walk(root):
            signature = patcher.signature(proto)
            if signature == patcher.ADD_SIGNATURE:
                functions["add"] = patcher.choice_wrapper(proto, False)
            elif signature == patcher.START_SIGNATURE:
                functions["start"] = patcher.choice_wrapper(proto, True)
        functions["native"] = patcher.choice_wrapper(
            patcher.native_choice_original(b"EventPSel"), True, synthetic=True)
        patcher.patch_fade_tracking(root)
        for name, index in (("fadein", 163), ("fadeout", 161), ("recover", 275),
                            ("registerin", 269), ("registerout", 268)):
            functions[name] = root.p[index]
        DIST.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pla-choice-fade-", dir=DIST) as tmp:
            output = Path(tmp)
            for name, proto in functions.items():
                proto = copy.deepcopy(proto)
                proto.upvalues = [(0, 0)] * len(proto.upvalues)
                (output / f"{name}.luac").write_bytes(
                    lua.write(header[:-1] + bytes([len(proto.upvalues)]), proto))
            (output / "harness.lua").write_text(COMBINED_HARNESS)
            result = subprocess.run([str(LUA53), str(output / "harness.lua"), str(output)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("COMBINED 23 passed", result.stdout)

    @unittest.skipUnless(LUA53 is not None and LUA53.is_file(), "set PLA_LUA53 for real Lua5.3 execution")
    def test_late_plus_recovers_visible_scene_and_preserves_outgoing_fade(self):
        assert ROMFS is not None and LUA53 is not None
        header, original = lua.read((ROMFS / patcher.SCRIPTS / "ev_sub116_0010.blua").read_bytes())
        candidate = copy.deepcopy(original)
        patcher.patch_fade_tracking(candidate)
        DIST.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pla-skip-fade-", dir=DIST) as tmp:
            output = Path(tmp)
            for variant, root in (("original", original), ("candidate", candidate)):
                for name, index in (("fadein", 110), ("fadeout", 108), ("recover", 206), ("registerin", 200), ("registerout", 199)):
                    proto = copy.deepcopy(root.p[index])
                    proto.upvalues = [(0, 0)] * len(proto.upvalues)
                    (output / f"{variant}-{name}.luac").write_bytes(lua.write(header[:-1] + bytes([len(proto.upvalues)]), proto))
            (output / "harness.lua").write_text(HARNESS)
            result = subprocess.run([str(LUA53), str(output / "harness.lua"), str(output)], capture_output=True, text=True, check=True)
            self.assertIn("original in early=false black=true", result.stdout)
            self.assertIn("candidate in early=false black=false", result.stdout)
            self.assertIn("candidate in,out early=false black=true", result.stdout)
            self.assertEqual(len(result.stdout.splitlines()), 6)


if __name__ == "__main__":
    unittest.main()

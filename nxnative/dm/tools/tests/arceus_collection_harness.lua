
local root=assert(arg[1]).."/"
for _,variant in ipairs({"sentinel","exact1","exacthalf","threequarter","four","mixed","manualreturn","large"}) do
 local events={}
 local requestReturn=false
 local function event(name) events[name]=(events[name] or 0)+1 end
 local target={
 IsCreatedSpawnHidePokemon=function() return true end,
 IsHidePokemon=function() return false end,
 Hit=function() event("hit") end,
 IsHitDone=function() return (events.hit or 0)>0 end,
 GetHitResultExp=function() return 10 end
 }
 local component={
 IsEventCancelRequest=function() return false end,
 IsRequestReturnPlayer=function() return requestReturn end,
 GetBallOutEventLandmarkItemTraget=function() return target end,
 PickEventTargetLandmarkItem=function() event("collect") end,
 OnBallOutAcitonSuccess=function() event("reaction") end,
 EndLandmarkItemAction=function() event("end") end,
 StartReturnPlayer=function() event("return") end,
 OnReturnPlayer=function() event("returned") end
 }
 local transform={GetLocalTranslation=function() return {} end,GetLocalRotation=function() return {} end,GetWorldTranslation=function() return {} end}
 local anim={Attack=function() event("attack") end,IsAnyAttack=function() return false end}
 local controller={
 __haxe_export_GetPokemonAnimationController=function() return anim end,
 EventStopMove=function() end,IsBallInWarp=function() return false end,
 GetRawGameObject=function() return transform end,Turn=function() end,
 IsBallInWarpInObject=function() return true end
 }
 local player={__haxe_export_GetTransform=function() return transform end,OnReturnBuddy=function() end}
 local context={
 __haxe_export_GetPokemonController=function() return controller end,
 __haxe_export_GetSelfPokemonComponent=function() return component end,
 __haxe_export_GetPlayerComponent=function() return player end,
 __haxe_export_GetBuddyManager=function() return {AddExp=function() event("exp") end} end
 }
 local state={m_state=0,m_farme=0,m_attackCount=0,m_hitFrame=0,m_landmarkType=0,m_isSuccess=false,m_isKillRequested=false,
 IsLargeAttack=function() return variant=="large" end,
 GetStateMachine=function() return {RequestEvent=function() return true end} end,
 GetNextState=function() return "done" end}
 local function loadstep(name)
 local f=assert(loadfile(root..name..".luac","b"))
 assert(debug.setupvalue(f,1,{buddy={state={free_move={FreeMoveSubStateBass={prototype={PreUpdate=function() end}}}}}}))
 assert(debug.setupvalue(f,2,{AppConfig={GetIntValue=function(_,key) if key=="item_get_delay" then return 2 else return 4 end end}}))
 assert(debug.setupvalue(f,3,{math={_Vector3Extention={Vector3Extention_Impl_={sub=function() return {} end}}}}))
 return f
 end
 local f=loadstep((variant=="mixed" or variant=="manualreturn" or variant=="large") and "exacthalf" or variant)
 local slow=loadstep("exact1")
 local done
 for tick=1,1000 do
  requestReturn=variant=="manualreturn" and tick>=10
  if ((variant=="mixed" and tick%17>7) and slow or f)(state,context)=="done" then done=tick;break end end
 print(variant,"done",done,"attack",events.attack,"hit",events.hit,"collect",events.collect,"return",events["return"],"state",state.m_state,"frame",state.m_farme)
 if variant=="manualreturn" then
  assert(done and events["return"]==1 and not events.hit and not events.collect)
 else
  assert(done and events.attack==1 and events.hit==1 and events.collect==1 and events["return"]==1)
 end
end

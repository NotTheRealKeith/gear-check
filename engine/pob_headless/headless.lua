-- Headless start-up for Path of Building 2, adapted from PoB2's HeadlessWrapper.lua
-- (Path of Building Community, MIT licence - see PathOfBuilding-LICENSE.md).
-- Expects the working directory to be the PoB2 program folder and GC_DIR to be set.
dofile(GC_DIR .. "/pob_headless/_SimpleGraphic.def.lua")

arg = arg or {}
function GetVirtualScreenSize() return 1920, 1080 end

__callbackTable__ = { }
function runCallback(name, ...)
	if __callbackTable__[name] then
		return __callbackTable__[name](...)
	elseif __mainObject__ and __mainObject__[name] then
		return __mainObject__[name](__mainObject__, ...)
	end
end

local l_require = require
function require(name)
	if name == "lcurl.safe" then return end
	return l_require(name)
end

dofile(GC_DIR .. "/pob_headless/trap_support.lua")
dofile("Launch.lua")
__mainObject__.continuousIntegrationMode = false
runCallback("OnInit")
runCallback("OnFrame")
if __mainObject__.promptMsg then
	error("Path of Building failed to start: " .. tostring(__mainObject__.promptMsg))
end
build = __mainObject__.main.modes["BUILD"]
if ModFlag and ModFlag.TrapTool == nil then ModFlag.TrapTool = 0 end

function loadBuildFromXML(xmlText, name)
	__mainObject__.main:SetMode("BUILD", false, name or "", xmlText)
	runCallback("OnFrame")
end

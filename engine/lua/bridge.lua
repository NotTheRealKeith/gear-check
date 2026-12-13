-- Gear Check engine: runs inside Path of Building 2 (headless) and answers
-- "does equipping this copied item make my build stronger or weaker?"
--
-- engine/pob_engine.py starts PoB2's own LuaJIT (lua51.dll), sets GC_DIR to the engine folder and
-- the working directory to PoB2's program folder, runs this file, then calls GC.init().
-- Every GC.* function returns JSON text, which pob_engine.py turns into Python dicts.
--
-- The engine files, loaded in this order (each can use the ones before it, through GC.lib):
--   helpers.lua     JSON, percentages, the verdict rules
--   skills.lua      weapon sets, which skill measures which set, trap weapons, skill pickers
--   flasks.lua      the verdict for flasks and charms
--   compare.lua     reading an item and comparing it in every slot it fits   (GC.compare)
--   finished.lua    the "Finished" tab: quality, sockets, runes             (GC.finish)
--   best_case.lua   the "Best case" tab: the best mods for the open slots   (GC.bestCase)
--   gear.lua        your gear, "I equipped it", the panel summary           (GC.gear, GC.equipLast ...)
-- PoB2 itself is started by pob_headless/headless.lua.

GC = {}
GC.lib = {}  -- each file adds its internal functions here, for the files after it

for _, name in ipairs({ "helpers", "skills", "flasks", "compare", "finished", "best_case", "gear" }) do
	dofile(GC_DIR .. "/lua/" .. name .. ".lua")
end

local json = GC.lib.helpers.json

-- Start PoB2 with no window (takes a few seconds).
function GC.init()
	dofile(GC_DIR .. "/pob_headless/headless.lua")
	GC.lib.helpers.useJson(require("dkjson"))
	return "ok"
end

-- Load a build file saved by PoB2. Returns its name, level, main skill and headline numbers.
function GC.loadBuild(path)
	local f, err = io.open(path, "rb")
	if not f then return json({ ok = false, error = "Can't open build file: " .. tostring(err) }) end
	local xml = f:read("*a")
	f:close()
	loadBuildFromXML(xml, path:match("([^/\\]+)%.xml$") or "build")
	GC.setSkills = {}  -- skill picks are per build; Gear Check re-applies the saved ones
	runCallback("OnFrame")
	local out = build.calcsTab.mainOutput
	local skill = build.calcsTab.mainEnv.player.mainSkill
	return json({
		ok = true,
		name = build.buildName,
		level = build.characterLevel,
		skill = skill and skill.activeEffect and skill.activeEffect.grantedEffect and skill.activeEffect.grantedEffect.name or "?",
		dps = out.FullDPS and out.FullDPS > 0 and out.FullDPS or out.CombinedDPS or out.TotalDPS or 0,
		life = out.Life, es = out.EnergyShield, ehp = out.TotalEHP,
	})
end

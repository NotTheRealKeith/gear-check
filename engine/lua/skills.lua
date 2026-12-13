-- skills.lua: which skill's damage is measured, weapon sets, and the trap weapon rule.
--
-- Your build can have two weapon sets (I and II) with different skills on each, e.g. daggers with
-- Viper Strike on set I and a trap weapon on set II. A weapon is only judged by the skill that uses
-- its set, and gear is measured with each set's own skill. onWeaponSet() does that by switching
-- PoB2's active weapon set and main skill for a moment, then switching back.
--
-- Also the skill pickers in the control panel: GC.skillsBySet, GC.setSetSkill, GC.listSkills,
-- GC.setMainSkill.
--
-- Uses: helpers.lua. Used by: compare.lua, finished.lua, gear.lua.

local H = GC.lib.helpers
local json, dpsOf = H.json, H.dpsOf

-- The name of the skill in a socket group (e.g. "Viper Strike"), or nil.
local function skillName(group)
	local d = group and group.displaySkillList and group.displaySkillList[1]
	return d and d.activeEffect and d.activeEffect.grantedEffect and d.activeEffect.grantedEffect.name
end

-- Does this skill group deal damage itself (not a buff, herald, curse or mark)?
local function isDamageSkill(group)
	local d = group and group.displaySkillList and group.displaySkillList[1]
	local types = d and d.activeEffect and d.activeEffect.grantedEffect and d.activeEffect.grantedEffect.skillTypes
	if not types then return false end
	if types[SkillType.Buff] or types[SkillType.Herald] or types[SkillType.Aura] or types[SkillType.HasReservation]
		or types[SkillType.Mark] or types[SkillType.AppliesCurse] then
		return false
	end
	return (types[SkillType.Attack] or types[SkillType.Damage] or types[SkillType.Trapped]) and true or false
end

-- Does this skill throw traps? (Then it needs a trap weapon in game.)
local function throwsTraps(group)
	local d = group and group.displaySkillList and group.displaySkillList[1]
	local types = d and d.activeEffect and d.activeEffect.grantedEffect and d.activeEffect.grantedEffect.skillTypes
	-- A trap skill's displayed part is what the trap triggers, so look for either half.
	return types and (types[SkillType.ThrowsTrap] or types[SkillType.TriggeredByTrap] or types[SkillType.Trapped])
		and true or false
end

-- Is this item a trap weapon (the "Trap Tool" base type)?
local function isTrapWeapon(item)
	local t = item and item.base and item.base.type
	return t ~= nil and t:find("Trap") ~= nil
end

-- How many weapon sets the build has (usually 2).
local function weaponSetCount()
	return build.itemsTab:GetWeaponSetCount()
end

-- Skill whose damage we measure for weapon set `set`: the one you picked for that set,
-- else your main skill if this is the set it runs on, else a damage skill only that set uses
-- (like Dagger Stab on your dagger set), else any damage skill usable on that set.
GC.setSkills = {}
local function skillGroupForSet(set)
	local list = build.skillsTab.socketGroupList
	local function usable(i)
		local g = list[i]
		return g and g.enabled ~= false and skillName(g) and g["set" .. set] ~= false
	end
	local picked = GC.setSkills[set]
	if picked and usable(picked) then return picked end
	local main = build.mainSocketGroup
	if build.calcsTab.mainEnv.weaponSet == set and usable(main) and isDamageSkill(list[main]) then return main end
	local function onlyThisSet(g)
		for s = 1, weaponSetCount() do
			if s ~= set and g["set" .. s] ~= false then return false end
		end
		return true
	end
	local fallback
	for i, g in ipairs(list) do
		if usable(i) and isDamageSkill(g) then
			if onlyThisSet(g) then return i end
			fallback = fallback or i
		end
	end
	if usable(build.mainSocketGroup) and isDamageSkill(list[build.mainSocketGroup]) then return build.mainSocketGroup end
	return fallback
end

-- Run fn() with PoB2 switched to weapon set `set`, using that set's skill as the main skill,
-- then switch back. Returns nil (and doesn't call fn) if no skill uses that set.
local function onWeaponSet(set, fn)
	local itemsTab = build.itemsTab
	local group = skillGroupForSet(set)
	if not group then return nil end
	if build.calcsTab.mainEnv.weaponSet == set and group == build.mainSocketGroup then
		return fn(skillName(build.skillsTab.socketGroupList[group]))
	end
	local oldSet, oldMain = itemsTab.activeItemSet.weaponSet, build.mainSocketGroup
	itemsTab.activeItemSet.weaponSet = set
	build.mainSocketGroup = group
	build.buildFlag = true
	runCallback("OnFrame")
	local ok, res
	if build.calcsTab.mainEnv.weaponSet == set then
		ok, res = pcall(fn, skillName(build.skillsTab.socketGroupList[group]))
	else
		ok = true
	end
	itemsTab.activeItemSet.weaponSet = oldSet
	build.mainSocketGroup = oldMain
	build.buildFlag = true
	runCallback("OnFrame")
	if not ok then error(res, 0) end
	return res
end

-- Damage skills you can pick for each weapon set, and which one is used now.
function GC.skillsBySet()
	local list = build.skillsTab.socketGroupList
	local mainSet = build.calcsTab.mainEnv.weaponSet
	local sets = {}
	for set = 1, weaponSetCount() do
		local options = {}
		for i, g in ipairs(list) do
			if g.enabled ~= false and skillName(g) and g["set" .. set] ~= false and isDamageSkill(g) then
				table.insert(options, { index = i, name = skillName(g) })
			end
		end
		sets[set] = { set = set, main = (set == mainSet), current = skillGroupForSet(set) or 0, options = options }
	end
	return json({ mainSet = mainSet, sets = sets })
end

-- Pick which skill's damage is measured for a weapon set (0 = let Gear Check choose).
function GC.setSetSkill(set, index)
	set, index = tonumber(set), tonumber(index)
	if not set then return json({ ok = false }) end
	GC.setSkills[set] = (index and index > 0) and index or nil
	return json({ ok = true, skill = skillName(build.skillsTab.socketGroupList[skillGroupForSet(set) or 0]) })
end

-- Skills you can pick as the "main skill" (whose damage Gear Check compares).
function GC.listSkills()
	local list = {}
	for i, group in ipairs(build.skillsTab.socketGroupList) do
		local d = group.displaySkillList and group.displaySkillList[1]
		local name = d and d.activeEffect and d.activeEffect.grantedEffect and d.activeEffect.grantedEffect.name
		if name and group.enabled ~= false then
			table.insert(list, { index = i, name = name, current = (i == build.mainSocketGroup) })
		end
	end
	return json(list)
end

function GC.setMainSkill(index)
	index = tonumber(index)
	if not index or not build.skillsTab.socketGroupList[index] then return json({ ok = false }) end
	build.mainSocketGroup = index
	build.buildFlag = true
	runCallback("OnFrame")
	local out = build.calcsTab.mainOutput
	local skill = build.calcsTab.mainEnv.player.mainSkill
	return json({ ok = true, skill = skill.activeEffect.grantedEffect.name, dps = dpsOf(out), life = out.Life,
		es = out.EnergyShield, ehp = out.TotalEHP, weaponSet = build.calcsTab.mainEnv.weaponSet })
end

GC.lib.skills = {
	skillName = skillName, isDamageSkill = isDamageSkill, throwsTraps = throwsTraps, isTrapWeapon = isTrapWeapon,
	weaponSetCount = weaponSetCount, skillGroupForSet = skillGroupForSet, onWeaponSet = onWeaponSet,
}

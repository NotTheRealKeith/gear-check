-- Gear Check bridge: runs inside Path of Building 2 (headless) and answers
-- "does equipping this copied item make my build stronger or weaker?"
--
-- Must be run with the working directory set to PoB2's "src" folder,
-- using PoB2's own LuaJIT (lua51.dll on Windows).

GC = {}

local dkjson
local function json(v) return dkjson.encode(v) end

local function stripColors(s)
	s = s:gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", "")
	return s
end

-- Collects lines from PoB's own tooltip comparison code.
local function lineCollector()
	local t = { lines = {} }
	function t:AddLine(_, text) table.insert(self.lines, text) end
	function t:AddSeparator() end
	return t
end

function GC.init()
	dofile(GC_DIR .. "/pob_headless/headless.lua")
	dkjson = require("dkjson")
	return "ok"
end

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

local function dpsOf(o)
	if o.FullDPS and o.FullDPS > 0 then return o.FullDPS end
	return o.CombinedDPS or o.TotalDPS or 0
end

local function pct(new, old)
	if not old or old == 0 then return (new and new > 0) and 100 or 0 end
	return (new / old - 1) * 100
end

local resists = { { "FireResist", "Fire" }, { "ColdResist", "Cold" }, { "LightningResist", "Lightning" }, { "ChaosResist", "Chaos" } }

-- Problems the swap would create that you didn't already have.
local function newProblems(base, new)
	local probs = {}
	for _, a in ipairs({ { "Str", "Strength" }, { "Dex", "Dexterity" }, { "Int", "Intelligence" } }) do
		local req = new["Req" .. a[1]] or 0
		local have = new[a[1]] or 0
		local baseReq, baseHave = base["Req" .. a[1]] or 0, base[a[1]] or 0
		if req > have and not (baseReq > baseHave) then
			table.insert(probs, string.format("Not enough %s (%d needed, you'd have %d)", a[2], req, have))
		end
	end
	for _, r in ipairs(resists) do
		local b, n = base[r[1]] or 0, new[r[1]] or 0
		if n < b - 0.5 and r[1] ~= "ChaosResist" then
			local cap = new[r[1] .. "Max"] or 75
			if n < cap then
				table.insert(probs, string.format("%s resistance drops to %d%% (was %d%%)", r[2], n, b))
			end
		end
	end
	return probs
end

local function verdict(dpsPct, ehpPct, problems)
	local score = dpsPct + ehpPct * 0.5
	local v
	if dpsPct >= 1 and ehpPct > -3 then v = "STRONGER"
	elseif ehpPct >= 3 and dpsPct > -1 then v = "STRONGER"
	elseif dpsPct <= -1 and ehpPct < 3 then v = "WEAKER"
	elseif ehpPct <= -3 and dpsPct < 1 then v = "WEAKER"
	elseif math.abs(dpsPct) < 1 and math.abs(ehpPct) < 3 then v = "NO REAL CHANGE"
	else v = "TRADE-OFF" end
	if #problems > 0 and v == "STRONGER" then v = "STRONGER (but check warnings)" end
	return v, score
end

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

local function throwsTraps(group)
	local d = group and group.displaySkillList and group.displaySkillList[1]
	local types = d and d.activeEffect and d.activeEffect.grantedEffect and d.activeEffect.grantedEffect.skillTypes
	-- A trap skill's displayed part is what the trap triggers, so look for either half.
	return types and (types[SkillType.ThrowsTrap] or types[SkillType.TriggeredByTrap] or types[SkillType.Trapped])
		and true or false
end

local function isTrapWeapon(item)
	local t = item and item.base and item.base.type
	return t ~= nil and t:find("Trap") ~= nil
end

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

-- Charm slots past what your belt allows don't count in PoB2's maths.
local function charmLimit()
	return build.calcsTab.mainOutput.CharmLimit or 0
end

local function slotIsUsable(slotName, slot)
	if slot.inactive then return false end
	local charmNum = slotName:match("^Charm (%d)$")
	if charmNum then return tonumber(charmNum) <= charmLimit() end
	if slot.weaponSet then return slot.weaponSet <= weaponSetCount() end
	return slot.shown()
end

local function statChanges(base, output)
	local tip = lineCollector()
	build:AddStatComparesToTooltip(tip, base, output, "")
	local changes = {}
	for _, l in ipairs(tip.lines) do
		local good = l:find(colorCodes.POSITIVE, 1, true) ~= nil
		local text = stripColors(l):gsub("^%s+", "")
		if text ~= "" and not text:match("^Player:$") and not text:match("^Minion:$") then
			table.insert(changes, { text = text, good = good })
		end
	end
	return changes
end

-- Flasks and charms barely move DPS or EHP, so judge them on their own numbers.
local function usesPerFill(d)
	if not d or not d.chargesMax or not d.chargesUsed or d.chargesUsed <= 0 then return 0 end
	return math.floor(d.chargesMax / d.chargesUsed)
end

local function sideVerdict(mainPct, newUses, oldUses)
	if mainPct >= 3 and newUses >= oldUses or newUses > oldUses and mainPct > -3 then return "STRONGER", 10 + mainPct end
	if mainPct <= -3 and newUses <= oldUses or newUses < oldUses and mainPct < 3 then return "WEAKER", -10 + mainPct end
	if math.abs(mainPct) < 3 and newUses == oldUses then return "NO REAL CHANGE", 0 end
	return "TRADE-OFF", mainPct
end

local function flaskOrCharmVerdict(item, cur)
	local lines = {}
	-- higherIsBetter: compare new vs old; equal values are shown as neutral
	local function add(fmt, new, old, higherIsBetter)
		local line = { text = string.format(fmt, new, old) }
		if math.abs(new - old) < 0.05 then line.neutral = true
		else line.good = (new > old) == higherIsBetter end
		table.insert(lines, line)
	end
	if item.base.flask then
		local new, old = item.flaskData, cur and cur.flaskData
		local kind = new.lifeTotal and "Life" or "Mana"
		local rNew = new.lifeTotal or new.manaTotal or 0
		if not old then return "STRONGER", 20, { { text = "Fills an empty flask slot", good = true } } end
		local rOld = old.lifeTotal or old.manaTotal or 0
		local dNew, dOld = new.duration or 0, old.duration or 0
		local uNew, uOld = usesPerFill(new), usesPerFill(old)
		add(kind .. " recovered per use: %d (was %d)", rNew, rOld, true)
		add("Uses per full flask: %d (was %d)", uNew, uOld, true)
		add("Recovery time: %.1fs (was %.1fs)", dNew, dOld, false)
		-- Half "how much it heals", half "how fast it heals".
		local ratePct = (dNew > 0 and dOld > 0) and pct(rNew / dNew, rOld / dOld) or 0
		local v, score = sideVerdict((pct(rNew, rOld) + ratePct) / 2, uNew, uOld)
		return v, score, lines
	end
	local new, old = item.charmData, cur and cur.charmData
	if not old then return "STRONGER", 20, { { text = "Fills an empty charm slot", good = true } } end
	local uNew, uOld = usesPerFill(new), usesPerFill(old)
	add("Lasts %.1fs (was %.1fs)", new.duration or 0, old.duration or 0, true)
	add("Uses per full charm: %d (was %d)", uNew, uOld, true)
	if cur.baseName ~= item.baseName then
		table.insert(lines, { text = "A different kind of charm (" .. item.baseName .. " instead of " .. cur.baseName
			.. "), so it does something else", neutral = true })
		return "DIFFERENT CHARM", 0, lines
	end
	local v, score = sideVerdict(pct(new.duration or 0, old.duration or 0), uNew, uOld)
	return v, score, lines
end

local function compareInSlot(item, slotName, slot, calcFunc, base)
	local itemsTab = build.itemsTab
	local cur = itemsTab.items[slot.selItemId]
	local output = calcFunc({ repSlotName = slotName, repItem = item }, true)
	local dpsP = pct(dpsOf(output), dpsOf(base))
	local ehpP = pct(output.TotalEHP or 0, base.TotalEHP or 0)
	local problems = newProblems(base, output)
	local levelReq = item.requirements and item.requirements.level or 0
	if levelReq > (build.characterLevel or 100) then
		table.insert(problems, 1, string.format("Needs level %d (you're level %d)", levelReq, build.characterLevel))
	end
	local v, score, own
	if item.base.flask or item.base.charm then
		v, score, own = flaskOrCharmVerdict(item, cur)
		if #problems > 0 and v == "STRONGER" then v = "STRONGER (but check warnings)" end
	else
		v, score = verdict(dpsP, ehpP, problems)
	end
	local changes = own or {}
	for _, c in ipairs(statChanges(base, output)) do table.insert(changes, c) end
	return {
		slot = slot.label or slotName,
		slotName = slotName,
		weaponSet = slot.weaponSet,
		kind = item.base.flask and "flask" or item.base.charm and "charm" or slot.weaponSet and "weapon" or "gear",
		replacing = cur and cur.name or "empty slot",
		verdict = v, score = score,
		dpsPct = dpsP, ehpPct = ehpP,
		dps = dpsOf(output), dpsBefore = dpsOf(base),
		lifeDiff = (output.Life or 0) - (base.Life or 0),
		esDiff = (output.EnergyShield or 0) - (base.EnergyShield or 0),
		moveDiff = ((output.EffectiveMovementSpeedMod or 1) - (base.EffectiveMovementSpeedMod or 1)) * 100,
		rarityDiff = ((output.EffectiveLootRarityMod or 1) - (base.EffectiveLootRarityMod or 1)) * 100,
		problems = problems,
		changes = changes,
	}
end

local function parseItem(itemText)
	itemText = itemText:gsub("\r\n", "\n")
	local ok, item = pcall(function() return new("Item"):Item(itemText) end)
	if not ok or not item or not item.base then return nil, tostring(item) end
	return item, itemText
end

local NOT_READABLE = "Couldn't read that item. Hover it in game and copy it with Ctrl+C."

-- Compare an item against every slot it fits. Returns a result table (see GC.compare).
local function compareItem(item)
	local itemsTab = build.itemsTab
	itemsTab:UpdateSockets()

	-- Gear slots are compared as things are now; weapon slots are compared per weapon set,
	-- each using a skill that set is actually used for.
	local gearSlots, setSlots = {}, {}
	for slotName, slot in pairs(itemsTab.slots) do
		if itemsTab:IsItemValidForSlot(item, slotName) and slotIsUsable(slotName, slot) then
			if slot.weaponSet then
				setSlots[slot.weaponSet] = setSlots[slot.weaponSet] or {}
				table.insert(setSlots[slot.weaponSet], slotName)
			else
				table.insert(gearSlots, slotName)
			end
		end
	end

	local results = {}
	if #gearSlots > 0 then
		local calcFunc, base = build.calcsTab:GetMiscCalculator()
		local mainSkill = skillName(build.skillsTab.socketGroupList[build.mainSocketGroup])
		local gearResults = {}
		for _, slotName in ipairs(gearSlots) do
			local r = compareInSlot(item, slotName, itemsTab.slots[slotName], calcFunc, base)
			r.skill = mainSkill
			r.skillSet = build.calcsTab.mainEnv.weaponSet
			table.insert(results, r)
			if r.kind == "gear" then table.insert(gearResults, r) end
		end
		-- Armour, rings etc. are worn on every weapon set, so also measure the damage of the
		-- other sets' own skills (e.g. Dagger Stab on a dagger swap set).
		local mainSet = build.calcsTab.mainEnv.weaponSet
		for set = 1, weaponSetCount() do
			local group = skillGroupForSet(set)
			if #gearResults > 0 and set ~= mainSet and group and group ~= build.mainSocketGroup then
				onWeaponSet(set, function(skill)
					local cf, b = build.calcsTab:GetMiscCalculator()
					for _, r in ipairs(gearResults) do
						local o = cf({ repSlotName = r.slotName, repItem = item }, true)
						r.otherSets = r.otherSets or {}
						table.insert(r.otherSets, { weaponSet = set, skill = skill,
							dpsPct = pct(dpsOf(o), dpsOf(b)), dpsBefore = dpsOf(b), dps = dpsOf(o) })
					end
					return true
				end)
			end
		end
		-- If it does nothing for the main skill but changes another set's damage, judge on that.
		for _, r in ipairs(gearResults) do
			if r.verdict == "NO REAL CHANGE" and r.otherSets then
				local most
				for _, o in ipairs(r.otherSets) do
					if not most or math.abs(o.dpsPct) > math.abs(most.dpsPct) then most = o end
				end
				if most and math.abs(most.dpsPct) >= 1 then
					r.verdict, r.score = verdict(most.dpsPct, r.ehpPct, r.problems)
					r.note = "Judged on " .. most.skill .. " (weapon set " .. ({ "I", "II", "III" })[most.weaponSet]
						.. "), since it doesn't change "
						.. (mainSkill or "your main skill") .. "."
				end
			end
		end
	end
	local skippedSets = {}
	for set = 1, weaponSetCount() do
		if setSlots[set] then
			local trapSkill = throwsTraps(build.skillsTab.socketGroupList[skillGroupForSet(set) or 0])
			local done = onWeaponSet(set, function(skill)
				local calcFunc, base = build.calcsTab:GetMiscCalculator()
				for _, slotName in ipairs(setSlots[set]) do
					local r = compareInSlot(item, slotName, itemsTab.slots[slotName], calcFunc, base)
					r.skill = skill
					-- Trap skills need a trap weapon in the game. PoB2 doesn't enforce that yet,
					-- so it would happily throw traps with a dagger.
					if trapSkill and slotName:match("^Weapon 1") and not isTrapWeapon(item) then
						table.insert(r.problems, 1, "Your trap skills need a trap weapon. " .. skill
							.. " can't be used if this replaces it.")
						r.verdict, r.score = "WEAKER", -100
						r.dpsPct, r.dps = -100, 0
					end
					table.insert(results, r)
				end
				return true
			end)
			if not done then table.insert(skippedSets, set) end
		end
	end
	if #results == 0 then
		local msg = "This item doesn't fit any slot your build uses (or it's not gear)."
		if #skippedSets > 0 then
			msg = "None of your skills use weapon set " .. table.concat(skippedSets, " or ") .. ", so there's nothing to compare it with."
		end
		return { ok = false, item = item.name, error = msg }
	end
	table.sort(results, function(a, b) return a.score > b.score end)
	if GC_TRAP_PATCHED and item.base.type == "TrapTool" then
		results[1].note = "Trap weapons aren't officially in Path of Building yet, so treat this one as a rough estimate."
	end
	return { ok = true, item = item.name, rarity = item.rarity, results = results }
end

function GC.compare(itemText)
	local item, text = parseItem(itemText)
	if not item then return json({ ok = false, error = NOT_READABLE, detail = text }) end
	local r = compareItem(item)
	if r.ok then
		GC.lastItem, GC.lastText = item, text
	end
	return json(r)
end

-- ===== "Finished": the item with the certain, cheap upgrades =====
-- 20% quality (Armourer's Scrap / Whetstone / Etcher), rune sockets up to what an Artificer's Orb
-- allows, and the best rune for your build in each empty socket. Nothing random (no exalts/Vaal).
local MAX_QUALITY = 20
local RUNE_TYPES = { Rune = true, SoulCore = true }

local function isJewellery(item)
	return item.type == "Ring" or item.type == "Amulet" or item.type == "Belt"
end

local function canTakeQuality(item)
	return item.base.quality ~= nil and not isJewellery(item) and not item.base.flask and not item.base.charm
		and item.type ~= "Quiver"
end

-- Artificer's Orb limit: 2 on body armour and two-handed weapons, 1 on other weapons and armour.
local function socketCap(item)
	if not (item.base.socketLimit and item.base.socketLimit > 0) or isJewellery(item) or item.type == "Quiver" then
		return 0
	end
	local cap = (item.type == "Body Armour" or (item.base.tags and item.base.tags.twohand)) and 2 or 1
	return math.min(cap, item.base.socketLimit)
end

local function copyItem(item)
	return new("Item"):Item(item:BuildRaw())
end

-- The item with quality and sockets done, plus which sockets are still empty.
local function finishBase(item)
	local f = copyItem(item)
	local changes = {}
	local locked = item.corrupted or item.sanctified or item.mirrored
	if not locked and canTakeQuality(f) and (f.quality or 0) < MAX_QUALITY then
		table.insert(changes, string.format("Quality %d%% → %d%%", f.quality or 0, MAX_QUALITY))
		f.quality = MAX_QUALITY
	end
	local have, cap = f.itemSocketCount or 0, locked and 0 or socketCap(f)
	if have < cap then
		table.insert(changes, (cap - have == 1) and "1 rune socket added" or ((cap - have) .. " rune sockets added"))
		f.itemSocketCount = cap
	end
	f:UpdateRunes()
	f:BuildAndParseRaw()
	local empty = {}
	for i = 1, f.itemSocketCount or 0 do
		if not f.runes[i] or f.runes[i] == "None" then table.insert(empty, i) end
	end
	return f, changes, empty, locked
end

-- Runes and soul cores that fit this item and that you're high enough level to use.
local function runeCandidates(item, locked)
	local list = {}
	for _, rune in ipairs(build.itemsTab:GetValidRunesForItem(item)) do
		if rune.name ~= "None" and RUNE_TYPES[rune.type] and (rune.req or 1) <= (build.characterLevel or 100)
			and not rune.limit and not rune.isSocketBound and (not locked or rune.canSocketInCorruptedSanctified) then
			table.insert(list, rune)
		end
	end
	return list
end

local function withRunes(f, sockets, runeName)
	local r = copyItem(f)
	for _, i in ipairs(sockets) do r.runes[i] = runeName end
	r:UpdateRunes()
	r:BuildAndParseRaw()
	return r
end

-- Pick the rune that helps most in the slot the item does best in (its best "as listed" result).
local function bestRune(f, empty, locked, target)
	local candidates = runeCandidates(f, locked)
	if #empty == 0 or #candidates == 0 or not target then return nil end
	local function pickWith(calcFunc, base)
		local best, bestScore
		for _, rune in ipairs(candidates) do
			local ok, r = pcall(withRunes, f, empty, rune.name)
			if ok then
				local out = calcFunc({ repSlotName = target.slotName, repItem = r }, true)
				local score = pct(dpsOf(out), dpsOf(base)) + pct(out.TotalEHP or 0, base.TotalEHP or 0) * 0.5
				if not bestScore or score > bestScore then best, bestScore = rune, score end
			end
		end
		return best
	end
	if target.weaponSet then
		return onWeaponSet(target.weaponSet, function()
			return pickWith(build.calcsTab:GetMiscCalculator())
		end)
	end
	return pickWith(build.calcsTab:GetMiscCalculator())
end

-- Compare the finished version of an item. The "I equipped it" item stays the one as listed.
function GC.finish(itemText)
	local item = parseItem(itemText)
	if not item then return json({ ok = false, error = NOT_READABLE }) end
	local asListed = compareItem(item)
	if not asListed.ok then return json(asListed) end
	local f, changes, empty, locked = finishBase(item)
	local rune = bestRune(f, empty, locked, asListed.results[1])
	if rune then
		f = withRunes(f, empty, rune.name)
		local effect = {}
		for _, line in ipairs(rune.lines) do
			if not line:match("^Bonded:") then table.insert(effect, line) end
		end
		table.insert(changes, rune.name .. " in " .. (#empty == 1 and "the empty socket" or ("all " .. #empty .. " sockets"))
			.. ": " .. table.concat(effect, ", "))
	end
	local r = compareItem(f)
	r.changes = changes
	r.locked = locked and true or false
	if #changes == 0 then
		r.nothingToDo = locked and "This item is corrupted, so it can't be improved."
			or "Nothing cheap left to add: it already has full quality and sockets."
	end
	return json(r)
end

-- "I equipped it": put the last compared item into a slot of the loaded build
-- (in memory only, so later checks compare against your new gear).
function GC.equipLast(slotName)
	local item = GC.lastItem
	local slot = build.itemsTab.slots[slotName]
	if not item or not slot then return json({ ok = false }) end
	build.itemsTab:AddItem(item, true)
	slot:SetSelItemId(item.id)
	build.itemsTab:PopulateSlots()
	build.itemsTab:AddUndoState()
	build.buildFlag = true
	runCallback("OnFrame")
	GC.lastItem = nil
	return json({ ok = true, item = item.name, slot = slot.label or slotName, text = GC.lastText })
end

function GC.summary()
	local out = build.calcsTab.mainOutput
	return json({ dps = dpsOf(out), life = out.Life, es = out.EnergyShield, ehp = out.TotalEHP })
end

-- Re-apply an item you told Gear Check you equipped (saved between sessions).
function GC.equipText(slotName, itemText)
	local ok, item = pcall(function() return new("Item"):Item(itemText) end)
	if not ok or not item or not item.base or not build.itemsTab.slots[slotName] then return json({ ok = false }) end
	GC.lastItem, GC.lastText = item, itemText
	return GC.equipLast(slotName)
end

-- Everything the inventory screen needs: what's in each slot, per weapon set.
local GEAR_SLOTS = { "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2", "Ring 3", "Belt",
	"Flask 1", "Flask 2", "Charm 1", "Charm 2", "Charm 3", "Arm 1", "Arm 2", "Leg 1", "Leg 2",
	"Prospero's Coin 1", "Prospero's Coin 2" }

local function describeItem(item)
	if not item then return nil end
	return {
		name = item.name, rarity = item.rarity, base = item.baseName, type = item.base and item.base.type,
		twoHanded = item.base and item.base.tags and item.base.tags.twohand and true or false,
		levelReq = item.requirements and item.requirements.level or 0,
		text = item:BuildRaw(),
	}
end

function GC.gear()
	local itemsTab = build.itemsTab
	local slots = {}
	for _, slotName in ipairs(GEAR_SLOTS) do
		local slot = itemsTab.slots[slotName]
		if slot then
			local shown = slotIsUsable(slotName, slot) or slot.selItemId ~= 0
			if slotName:match("^Arm") or slotName:match("^Leg") then shown = slot.selItemId ~= 0 end
			slots[slotName] = { shown = shown,
				locked = not slotIsUsable(slotName, slot), item = describeItem(itemsTab.items[slot.selItemId]) }
		end
	end
	local sets = {}
	for set = 1, weaponSetCount() do
		local s = { skill = skillName(build.skillsTab.socketGroupList[skillGroupForSet(set) or 0]) }
		for _, hand in ipairs({ "Weapon 1", "Weapon 2" }) do
			local slot = itemsTab.slots[set == 1 and hand or set == 2 and hand .. " Swap" or hand .. " Set 3"]
			s[hand == "Weapon 1" and "main" or "off"] = { slotName = slot.slotName, item = describeItem(itemsTab.items[slot.selItemId]) }
		end
		sets[set] = s
	end
	return json({ ok = true, slots = slots, weaponSets = sets, activeSet = build.calcsTab.mainEnv.weaponSet,
		charmLimit = charmLimit(), level = build.characterLevel })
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

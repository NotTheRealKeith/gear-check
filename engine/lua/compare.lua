-- compare.lua: reading a copied item and comparing it in every slot it fits. The heart of Gear Check.
--
-- For each slot the item fits, PoB2 works out your build with the item swapped in
-- (calcsTab:GetMiscCalculator) and lists what changes (build:AddStatComparesToTooltip, the same lines
-- PoB2 shows in its own tooltips). From the damage % and toughness % comes the verdict.
--
--   gear (armour, rings, ...)  compared as you are now, and also measured with each other weapon
--                              set's own skill (otherSets)
--   weapons                    compared on their own weapon set, with that set's skill
--   flasks and charms          judged by flasks.lua
--
-- GC.compare(itemText) is what the hotkey calls. Its result:
--   { ok, item, rarity, results = { one per slot, best first:
--       slot, slotName, weaponSet, kind ("gear"/"weapon"/"flask"/"charm"), replacing, verdict, score,
--       dpsPct, ehpPct, dps, dpsBefore, lifeDiff, esDiff, moveDiff, rarityDiff,
--       problems (warnings; resDrops = the resistance ones; reqShort/levelShort = requirements you'd miss), resists (each resistance before/after/cap),
--       changes (PoB2's stat lines), skill, otherSets, note } }
--   or { ok = false, error = "plain-language reason" }
--
-- GC.score(itemText) is the quick version for the Market list (see below).
--
-- Uses: helpers.lua, skills.lua, flasks.lua. Used by: finished.lua, best_case.lua, gear.lua.

local H, S = GC.lib.helpers, GC.lib.skills
local json, dpsOf, pct, verdict = H.json, H.dpsOf, H.pct, H.verdict
local perUse = H.mainSkillShowsAverage  -- true: the damage number is per use (hit + poison), not DPS
local skillName, skillGroupForSet, onWeaponSet = S.skillName, S.skillGroupForSet, S.onWeaponSet
local weaponSetCount, throwsTraps, isTrapWeapon = S.weaponSetCount, S.throwsTraps, S.isTrapWeapon
local flaskOrCharmVerdict = GC.lib.flasks.flaskOrCharmVerdict

-- PoB2 colours its tooltip text with codes like ^xFF0000 or ^7; this removes them.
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

local resists = { { "FireResist", "Fire" }, { "ColdResist", "Cold" }, { "LightningResist", "Lightning" }, { "ChaosResist", "Chaos" } }

-- Problems the swap would create that you didn't already have.
-- Also returns resDrops (the resistance warnings) and reqShort ({ attr = "Str", need, have } for each
-- attribute you'd be short of; PoB2's requirement maths, so e.g. Giant's Blood is counted).
local function newProblems(base, new)
	local probs, reqShort = {}, {}
	for _, a in ipairs({ { "Str", "Strength" }, { "Dex", "Dexterity" }, { "Int", "Intelligence" } }) do
		local req = new["Req" .. a[1]] or 0
		local have = new[a[1]] or 0
		local baseReq, baseHave = base["Req" .. a[1]] or 0, base[a[1]] or 0
		if req > have and not (baseReq > baseHave) then
			table.insert(probs, string.format("Not enough %s (%d needed, you'd have %d)", a[2], req, have))
			table.insert(reqShort, { attr = a[1], need = req, have = have })
		end
	end
	local resDrops = {}  -- the resistance ones; the popup shows them in its resistance row instead
	for _, r in ipairs(resists) do
		local b, n = base[r[1]] or 0, new[r[1]] or 0
		if n < b - 0.5 and r[1] ~= "ChaosResist" then
			local cap = new[r[1] .. "Max"] or 75
			if n < cap then
				local text = string.format("%s resistance drops to %d%% (was %d%%)", r[2], n, b)
				table.insert(probs, text)
				table.insert(resDrops, text)
			end
		end
	end
	return probs, resDrops, reqShort
end

-- Each resistance before and after the swap, for the popup's resistance row:
--   now / after   what counts in game (capped), total = before the cap (the part over the cap is spare),
--   cap           the most it can be (75% unless something raises it)
local function resistRow(base, new)
	local row = {}
	for _, r in ipairs(resists) do
		table.insert(row, { name = r[2], now = base[r[1]] or 0, after = new[r[1]] or 0,
			nowTotal = base[r[1] .. "Total"] or base[r[1]] or 0, afterTotal = new[r[1] .. "Total"] or new[r[1]] or 0,
			cap = new[r[1] .. "Max"] or 75 })
	end
	return row
end

-- Charm slots past what your belt allows don't count in PoB2's maths.
local function charmLimit()
	return build.calcsTab.mainOutput.CharmLimit or 0
end

-- Does this slot count? Not if PoB2 has it switched off, if it's a charm slot your belt doesn't
-- unlock, or a weapon set the build doesn't have.
local function slotIsUsable(slotName, slot)
	if slot.inactive then return false end
	local charmNum = slotName:match("^Charm (%d)$")
	if charmNum then return tonumber(charmNum) <= charmLimit() end
	if slot.weaponSet then return slot.weaponSet <= weaponSetCount() end
	return slot.shown()
end

-- PoB2's own stat comparison lines (as in its tooltips), with whether each change is good.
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

-- Compare `item` in one slot, with the calculator `calcFunc` and the current build output `base`.
-- `quick` skips PoB2's stat lines (the Market list scores many items and doesn't show them).
local function compareInSlot(item, slotName, slot, calcFunc, base, quick)
	local itemsTab = build.itemsTab
	local cur = itemsTab.items[slot.selItemId]
	local output = calcFunc({ repSlotName = slotName, repItem = item }, true)
	local dpsP = pct(dpsOf(output), dpsOf(base))
	local ehpP = pct(output.TotalEHP or 0, base.TotalEHP or 0)
	local problems, resDrops, reqShort = newProblems(base, output)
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
	if not quick then
		for _, c in ipairs(statChanges(base, output)) do table.insert(changes, c) end
	end
	return {
		slot = slot.label or slotName,
		slotName = slotName,
		weaponSet = slot.weaponSet,
		kind = item.base.flask and "flask" or item.base.charm and "charm" or slot.weaponSet and "weapon" or "gear",
		replacing = cur and cur.name or "empty slot",
		verdict = v, score = score,
		dpsPct = dpsP, ehpPct = ehpP,
		dps = dpsOf(output), dpsBefore = dpsOf(base), perUse = perUse(),
		ehp = output.TotalEHP or 0, ehpBefore = base.TotalEHP or 0,
		lifeDiff = (output.Life or 0) - (base.Life or 0),
		esDiff = (output.EnergyShield or 0) - (base.EnergyShield or 0),
		moveDiff = ((output.EffectiveMovementSpeedMod or 1) - (base.EffectiveMovementSpeedMod or 1)) * 100,
		rarityDiff = ((output.EffectiveLootRarityMod or 1) - (base.EffectiveLootRarityMod or 1)) * 100,
		problems = problems,
		resDrops = resDrops,
		reqShort = reqShort,
		levelShort = levelReq > (build.characterLevel or 100) and levelReq or nil,
		resists = (item.base.flask or item.base.charm) and nil or resistRow(base, output),
		resPenalty = tonumber(build.configTab.input.resistancePenalty),  -- PoB2 Configuration tab; nil = its default
		changes = changes,
	}
end

-- Turn copied item text into a PoB2 item. Returns nil (and the error) if PoB2 can't read it.
local function parseItem(itemText)
	itemText = itemText:gsub("\r\n", "\n")
	local ok, item = pcall(function() return new("Item"):Item(itemText) end)
	if not ok or not item or not item.base then return nil, tostring(item) end
	return item, itemText
end

local NOT_READABLE = "Couldn't read that item. Hover it in game and copy it with Ctrl+C."

-- Compare an item against every slot it fits. Returns a result table (see GC.compare).
-- `quick` (the Market list): no PoB2 stat lines, and gear isn't measured on the other weapon sets.
local function compareItem(item, quick)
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
			local r = compareInSlot(item, slotName, itemsTab.slots[slotName], calcFunc, base, quick)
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
			if #gearResults > 0 and not quick and set ~= mainSet and group and group ~= build.mainSocketGroup then
				onWeaponSet(set, function(skill)
					local cf, b = build.calcsTab:GetMiscCalculator()
					for _, r in ipairs(gearResults) do
						local o = cf({ repSlotName = r.slotName, repItem = item }, true)
						r.otherSets = r.otherSets or {}
						table.insert(r.otherSets, { weaponSet = set, skill = skill,
							dpsPct = pct(dpsOf(o), dpsOf(b)), dpsBefore = dpsOf(b), dps = dpsOf(o),
							perUse = perUse() })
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
					local r = compareInSlot(item, slotName, itemsTab.slots[slotName], calcFunc, base, quick)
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

-- GC.score(itemText): a quick compare for the Market list (app/market.py). Same verdict maths, but
-- no stat lines, no other weapon sets, and it doesn't become the "last checked item", so
-- "I equipped it" still means the item you checked yourself. Result: { ok, item, best = the best
-- slot's result (as in GC.compare) } or { ok = false, error }. `best` is the result in its "home" slot:
--   1. `slotName` (e.g. "Weapon 1") if given and the item fits there: listings are compared where your
--      own item goes,
--   2. else the slot you're already wearing it in (copying your own gear to find something like it),
--   3. else, for weapons, your main weapon set (not a barely used set where anything looks great),
--   4. else the best slot.
local function homeResult(r, slotName)
	for _, res in ipairs(r.results) do
		if slotName and slotName ~= "" and res.slotName == slotName then return res end
	end
	for _, res in ipairs(r.results) do
		if res.replacing == r.item then return res end
	end
	local mainSet = build.calcsTab.mainEnv.weaponSet
	for _, res in ipairs(r.results) do
		if res.weaponSet and res.weaponSet == mainSet then return res end
	end
	return r.results[1]
end

function GC.score(itemText, slotName)
	local item = parseItem(itemText)
	if not item then return json({ ok = false, error = NOT_READABLE }) end
	local r = compareItem(item, true)
	if not r.ok then return json(r) end
	return json({ ok = true, item = r.item, best = homeResult(r, slotName) })
end

GC.lib.compare = {
	parseItem = parseItem, NOT_READABLE = NOT_READABLE, compareItem = compareItem,
	slotIsUsable = slotIsUsable, charmLimit = charmLimit,
}

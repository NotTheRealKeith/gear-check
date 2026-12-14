-- finished.lua: the "Finished" tab, and choosing runes.
--
-- ===== "Finished": the item with the certain, cheap upgrades =====
-- 20% quality (Armourer's Scrap / Whetstone / Etcher), rune sockets up to what an Artificer's Orb
-- allows, and the best rune for your build in each empty socket. Nothing random (no exalts/Vaal).
--
-- Market items are usually unfinished, so "as listed" undersells them. Rune tiers: you can tell
-- Gear Check which tier you have (Lesser / Normal / Greater / Perfect, or a soul core); it then picks
-- the best rune of that tier and shows what every tier would give.
--
-- GC.finish(itemText, tier) returns a compare.lua result plus:
--   changes (what was done, in words), runeTiers (per tier: name, dpsPct, ehpPct, chosen),
--   locked (corrupted etc.), nothingToDo (why nothing could be added)
--
-- Uses: helpers.lua, skills.lua, compare.lua. Used by: best_case.lua.

local H, C = GC.lib.helpers, GC.lib.compare
local json, dpsOf, pct = H.json, H.dpsOf, H.pct
local onWeaponSet = GC.lib.skills.onWeaponSet
local parseItem, NOT_READABLE, compareItem = C.parseItem, C.NOT_READABLE, C.compareItem

local MAX_QUALITY = 20
local RUNE_TYPES = { Rune = true, SoulCore = true }

local function isJewellery(item)
	return item.type == "Ring" or item.type == "Amulet" or item.type == "Belt"
end

-- Can this item take quality? Armour and weapons can; jewellery, quivers, flasks and charms can't here.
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

-- A separate copy of an item, so changes don't touch the original.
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

-- A copy of `f` with `runeName` in each of the `sockets`.
local function withRunes(f, sockets, runeName)
	local r = copyItem(f)
	for _, i in ipairs(sockets) do r.runes[i] = runeName end
	r:UpdateRunes()
	r:BuildAndParseRaw()
	return r
end

-- Score items in the slot of `target` (a result from compareItem) against what you wear now:
-- +1 per 1% damage, +0.5 per 1% toughness (the same weighting as the verdict). Weapon slots are
-- scored on their own weapon set with that set's skill.
local function scoreItems(target, items)
	local function run()
		local calcFunc, base = build.calcsTab:GetMiscCalculator()
		-- scores.parts[i] keeps the damage % and toughness % separately, for showing per rune tier.
		local scores = { parts = {} }
		for i, it in ipairs(items) do
			local out = calcFunc({ repSlotName = target.slotName, repItem = it }, true)
			local dps, ehp = pct(dpsOf(out), dpsOf(base)), pct(out.TotalEHP or 0, base.TotalEHP or 0)
			scores[i] = dps + ehp * 0.5
			scores.parts[i] = { dps = dps, ehp = ehp }
		end
		return scores
	end
	if target.weaponSet then return onWeaponSet(target.weaponSet, run) or {} end
	return run()
end

-- Rune tiers, lowest first. Regular runes come as "Lesser X Rune", "X Rune", "Greater X Rune" and
-- "Perfect X Rune"; soul cores and one-off named runes are "other".
local RUNE_TIERS = { "lesser", "normal", "greater", "perfect" }

local function runeTier(rune, names)
	if rune.type ~= "Rune" then return "other" end
	local t = rune.name:match("^(%a+) .+ Rune$")
	if t == "Lesser" or t == "Greater" or t == "Perfect" then return t:lower() end
	if names["Lesser " .. rune.name] then return "normal" end
	return "other"
end

-- Pick the rune that helps most in the slot the item does best in (its best "as listed" result).
-- `tier` ("lesser", "normal", "greater", "perfect", "other" = soul core or special rune; anything else
-- means any rune) limits the pick to
-- the runes the user actually has. If that tier isn't available at their level, the next one down is used.
-- Also returns the best rune of every tier, with its damage % and toughness %, for the popup's rune row.
local function bestRune(f, empty, locked, target, tier)
	local candidates = runeCandidates(f, locked)
	if #empty == 0 or #candidates == 0 or not target then return nil end
	local names = {}
	for _, rune in ipairs(candidates) do names[rune.name] = true end
	local runes, items = {}, {}
	for _, rune in ipairs(candidates) do
		local ok, r = pcall(withRunes, f, empty, rune.name)
		if ok then
			table.insert(runes, rune)
			table.insert(items, r)
		end
	end
	local scores = scoreItems(target, items)
	local best, bestScore, perTier = nil, nil, {}
	for i, rune in ipairs(runes) do
		if scores[i] then
			if not bestScore or scores[i] > bestScore then best, bestScore = rune, scores[i] end
			local t = runeTier(rune, names)
			if not perTier[t] or scores[i] > perTier[t].score then
				perTier[t] = { rune = rune, score = scores[i], parts = scores.parts[i] }
			end
		end
	end
	local chosen = best
	local wanted
	for i, t in ipairs(RUNE_TIERS) do if t == tier then wanted = i end end
	if tier == "other" and perTier.other then
		chosen = perTier.other.rune
	elseif wanted then
		for i = wanted, 1, -1 do
			if perTier[RUNE_TIERS[i]] then chosen = perTier[RUNE_TIERS[i]].rune; break end
		end
	end
	local tiers = {}
	for _, t in ipairs({ "lesser", "normal", "greater", "perfect", "other" }) do
		local p = perTier[t]
		if p then
			table.insert(tiers, { tier = t, name = p.rune.name, dpsPct = p.parts.dps, ehpPct = p.parts.ehp,
				chosen = p.rune == chosen })
		end
	end
	return chosen, tiers
end

-- The finished item (quality, sockets, best rune), what was changed, and whether it's corrupted.
local function finishedItem(item, target, tier)
	local f, changes, empty, locked = finishBase(item)
	local rune, tiers = bestRune(f, empty, locked, target, tier)
	if rune then
		f = withRunes(f, empty, rune.name)
		local effect = {}
		for _, line in ipairs(rune.lines) do
			if not line:match("^Bonded:") then table.insert(effect, line) end
		end
		table.insert(changes, rune.name .. " in " .. (#empty == 1 and "the empty socket" or ("all " .. #empty .. " sockets"))
			.. ": " .. table.concat(effect, ", "))
	end
	return f, changes, locked, tiers
end

-- Compare the finished version of an item. The "I equipped it" item stays the one as listed.
function GC.finish(itemText, tier)
	local item = parseItem(itemText)
	if not item then return json({ ok = false, error = NOT_READABLE }) end
	local asListed = compareItem(item)
	if not asListed.ok then return json(asListed) end
	local f, changes, locked, tiers = finishedItem(item, asListed.results[1], tier)
	local r = compareItem(f)
	r.changes = changes
	r.runeTiers = tiers
	r.locked = locked and true or false
	if #changes == 0 then
		r.nothingToDo = locked and "This item is corrupted, so it can't be improved."
			or "Nothing cheap left to add: it already has full quality and sockets."
	end
	return json(r)
end

GC.lib.finished = { finishedItem = finishedItem, scoreItems = scoreItems }

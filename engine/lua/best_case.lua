-- best_case.lua: the "Best case" tab.
--
-- Finished (finished.lua), plus the best mod for your build in each open prefix/suffix slot,
-- at its best roll. A rare item can have 3 prefixes and 3 suffixes.
--
-- Which slots are open: an Advanced copy (Ctrl+Alt+C) labels every mod as prefix or suffix. A plain
-- copy doesn't, so existingAffixes() works it out by matching the mod lines against PoB2's list of
-- mods this base can roll (the result is then marked "estimated").
--
-- PoB2's mod data says which mods a base can roll (weight 1) or not (0), but not how likely each
-- is: PoE2 doesn't publish its spawn weights. So instead of odds, we count how many of the mods it
-- could still roll would actually help.
--
-- GC.bestCase(itemText, tier) returns a compare.lua result plus what finished.lua adds, and:
--   added (the mods added: type, text, gain), open (open prefix/suffix slots),
--   useful / possible (how many of the mods it can still roll would help), estimated
--
-- Uses: helpers.lua, compare.lua, finished.lua.

local json = GC.lib.helpers.json
local C, F = GC.lib.compare, GC.lib.finished
local parseItem, NOT_READABLE, compareItem = C.parseItem, C.NOT_READABLE, C.compareItem
local finishedItem, scoreItems = F.finishedItem, F.scoreItems

-- "+(30-39) to maximum Life" and "+37 to maximum Life" both become "+# to maximum life".
local function modShape(line)
	return (line:lower():gsub("%(%-?[%d%.]+%-%-?[%d%.]+%)", "#"):gsub("%-?%d+%.?%d*", "#"):gsub("%s+", " "))
end

-- Mods this base can roll, at this item level.
local function rollableMods(item)
	local list = {}
	for modId, mod in pairs(item.affixes or {}) do
		if (mod.type == "Prefix" or mod.type == "Suffix") and (mod.level or 0) <= (item.itemLevel or 100)
			and item:GetModSpawnWeight(mod) > 0 then
			list[modId] = mod
		end
	end
	return list
end

-- Which prefixes/suffixes the item already has. Advanced copy (Ctrl+Alt+C) labels them; plain copy
-- doesn't, so then we match each mod line against what the base can roll.
local function existingAffixes(item, pool)
	local found = { Prefix = 0, Suffix = 0, groups = {}, unknown = 0, labelled = false }
	local function count(list, kind)
		for _, a in ipairs(list or {}) do
			local mod = a.modId and item.affixes[a.modId]
			if mod then
				found[kind] = found[kind] + 1
				found.groups[mod.group or a.modId] = true
				found.labelled = true
			end
		end
	end
	count(item.prefixes, "Prefix")
	count(item.suffixes, "Suffix")
	if found.labelled then return found end

	-- Plain copy: work it out from the mod text. A mod line can come from a single mod, or be part of a
	-- "hybrid" mod that puts two or three lines in one slot (e.g. "+Evasion / +Energy Shield"). Several
	-- explanations can fit, so we try every combination of hybrids and keep the one that needs the fewest
	-- mods. Everything is done in a fixed order so the answer is the same every run.
	local ids = {}
	for id in pairs(pool) do table.insert(ids, id) end
	table.sort(ids)
	local byShape = {}  -- line shape -> the mods (with ids) that can produce that line
	for _, id in ipairs(ids) do
		local mod = pool[id]
		for i = 1, #mod do
			local shape = modShape(mod[i])
			byShape[shape] = byShape[shape] or {}
			table.insert(byShape[shape], { id = id, mod = mod })
		end
	end
	-- Each mod line on the item, by shape, with its first number.
	local lines, shapes = {}, {}
	for _, ml in ipairs(item.explicitModLines) do
		if not (ml.crafted or ml.enchant or ml.rune or ml.implicit or ml.desecrated) then
			for part in ml.line:gmatch("[^\n]+") do
				local shape = modShape(part)
				if not lines[shape] then table.insert(shapes, shape) end
				lines[shape] = { value = tonumber(part:match("%-?%d+%.?%d*")) }
			end
		end
	end
	table.sort(shapes)
	local function range(modLine)
		local lo, hi = modLine:match("%((%-?[%d%.]+)%-(%-?[%d%.]+)%)")
		return tonumber(lo), tonumber(hi)
	end

	-- Hybrids that could be on the item: all their lines are there, and each line's value is at least the
	-- hybrid's lowest roll for it.
	local hybrids, seen = {}, {}
	for _, shape in ipairs(shapes) do
		for _, c in ipairs(byShape[shape] or {}) do
			local mod = c.mod
			if #mod > 1 and not seen[c.id] then
				seen[c.id] = true
				local fits = true
				for i = 1, #mod do
					local l = lines[modShape(mod[i])]
					local lo = range(mod[i])
					if not l or (l.value and lo and l.value < lo) then fits = false end
				end
				if fits then table.insert(hybrids, c) end
			end
		end
	end
	table.sort(hybrids, function(a, b) return a.id < b.id end)
	while #hybrids > 12 do table.remove(hybrids) end  -- never happens in practice; keeps the search small

	-- How one explanation (a set of hybrids) accounts for the lines. Returns nil if it can't be right.
	local function explain(chosen)
		local result = { Prefix = 0, Suffix = 0, groups = {}, unknown = 0, mods = 0 }
		local used = {}  -- shape -> { lo, hi } still to explain after the hybrids' rolls are taken off
		for _, c in ipairs(chosen) do
			result[c.mod.type] = result[c.mod.type] + 1
			result.groups[c.mod.group or c.mod.affix] = true
			result.mods = result.mods + 1
			for i = 1, #c.mod do
				local shape = modShape(c.mod[i])
				if used[shape] then return nil end  -- two hybrids on the same line: not considered
				local v = lines[shape].value
				local lo, hi = range(c.mod[i])
				if v and lo then used[shape] = { v - hi, v - lo } else used[shape] = { 0, 0 } end
			end
		end
		for _, shape in ipairs(shapes) do
			local left = used[shape]
			if not (left and left[1] <= 0) then
				-- This line (or what a hybrid leaves of it) needs one more single-line mod.
				local kinds, pick = {}, nil
				for _, c in ipairs(byShape[shape] or {}) do
					if #c.mod == 1 then
						local lo, hi = range(c.mod[1])
						-- After a hybrid, the leftover must be something a single mod can roll.
						if not left or not lo or (hi >= left[1] and lo <= left[2]) then
							kinds[c.mod.type] = true
							pick = pick or c.mod
						end
					end
				end
				if left and not pick then return nil end
				if pick and not (kinds.Prefix and kinds.Suffix) then
					result[pick.type] = result[pick.type] + 1
					result.groups[pick.group or pick.affix] = true
				else
					result.unknown = result.unknown + 1
				end
				result.mods = result.mods + 1
			end
		end
		return result
	end

	-- Try every combination of hybrids; fewest mods wins, then fewest hybrids (first found on a tie).
	local best, bestHybrids
	for mask = 0, 2 ^ #hybrids - 1 do
		local chosen = {}
		for i = 1, #hybrids do
			if math.floor(mask / 2 ^ (i - 1)) % 2 == 1 then table.insert(chosen, hybrids[i]) end
		end
		local r = explain(chosen)
		if r and (not best or r.mods < best.mods or (r.mods == best.mods and #chosen < bestHybrids)) then
			best, bestHybrids = r, #chosen
		end
	end
	if best then
		found.Prefix, found.Suffix, found.groups, found.unknown = best.Prefix, best.Suffix, best.groups, best.unknown
	else
		found.unknown = #shapes  -- nothing fits; treat every line as using a slot
	end
	return found
end

-- The item with extra mod lines (rolled at `roll`, 0 = worst, 1 = best) added as explicit mods.
local function withMods(f, mods, roll)
	local lines = { f:BuildRaw() }
	for _, mod in ipairs(mods) do
		for i = 1, #mod do table.insert(lines, itemLib.applyRange(mod[i], roll)) end
	end
	return new("Item"):Item(table.concat(lines, "\n"))
end

-- Compare the item at its best case (see the top of this file).
function GC.bestCase(itemText, tier)
	local item = parseItem(itemText)
	if not item then return json({ ok = false, error = NOT_READABLE }) end
	local asListed = compareItem(item)
	if not asListed.ok then return json(asListed) end
	local target = asListed.results[1]
	local f, changes, locked, tiers = finishedItem(item, target, tier)
	local function notPossible(why)
		local r = compareItem(f)
		r.changes, r.nothingToDo, r.runeTiers = changes, why, tiers
		return json(r)
	end
	if locked then return notPossible("This item is corrupted, so no more mods can be added.") end
	if item.rarity ~= "RARE" then
		return notPossible(item.rarity == "UNIQUE" and "Uniques can't get extra mods."
			or "Only rare items can be Exalted. Make it rare first (Regal Orb), then check again.")
	end

	local pool = rollableMods(f)
	local have = existingAffixes(f, pool)
	-- A rare can have 3 prefixes and 3 suffixes. (PoB2 only sets affixLimit on items from its own crafter.)
	local perSide = (f.affixLimit and f.affixLimit > 0) and f.affixLimit / 2 or 3
	local open = { Prefix = math.max(perSide - have.Prefix, 0), Suffix = math.max(perSide - have.Suffix, 0) }
	-- Lines we couldn't place still use up slots, so take them off the side with more room.
	for _ = 1, have.unknown do
		local side = open.Prefix >= open.Suffix and "Prefix" or "Suffix"
		open[side] = math.max(open[side] - 1, 0)
	end
	if open.Prefix + open.Suffix == 0 then
		return notPossible("No open mod slots: it already has " .. perSide .. " prefixes and " .. perSide .. " suffixes.")
	end

	-- Best tier of each mod group it could still roll, on the sides that have room.
	-- (Sorted by id, so ties always go the same way.)
	local ids = {}
	for id in pairs(pool) do table.insert(ids, id) end
	table.sort(ids)
	local bestTier, groups = {}, {}
	for _, id in ipairs(ids) do
		local mod = pool[id]
		local g = mod.group or mod.affix
		if open[mod.type] > 0 and not have.groups[g] and (not bestTier[g] or mod.level > bestTier[g].level) then
			if not bestTier[g] then table.insert(groups, g) end
			bestTier[g] = mod
		end
	end
	local candidates, items = {}, {}
	for _, g in ipairs(groups) do
		local mod = bestTier[g]
		local ok, it = pcall(withMods, f, { mod }, 1)
		if ok and it then
			table.insert(candidates, mod)
			table.insert(items, it)
		end
	end
	local scores = scoreItems(target, items)
	local finishedScore = scoreItems(target, { f })[1] or 0
	local ranked = {}
	for i, mod in ipairs(candidates) do
		if scores[i] then table.insert(ranked, { mod = mod, gain = scores[i] - finishedScore, order = i }) end
	end
	table.sort(ranked, function(a, b)
		if a.gain ~= b.gain then return a.gain > b.gain end
		return a.order < b.order
	end)

	-- Fill each open slot with the best remaining mod, and count the ones that would help (+1 or more).
	local chosen, taken = {}, { Prefix = 0, Suffix = 0 }
	local useful = { Prefix = 0, Suffix = 0 }
	local total = { Prefix = 0, Suffix = 0 }
	for _, c in ipairs(ranked) do
		local side = c.mod.type
		total[side] = total[side] + 1
		if c.gain >= 1 then useful[side] = useful[side] + 1 end
		if taken[side] < open[side] and c.gain > 0 then
			taken[side] = taken[side] + 1
			table.insert(chosen, c)
		end
	end
	local mods, added = {}, {}
	for _, c in ipairs(chosen) do
		table.insert(mods, c.mod)
		local text = {}
		for i = 1, #c.mod do table.insert(text, itemLib.applyRange(c.mod[i], 1)) end
		table.insert(added, { type = c.mod.type, text = table.concat(text, ", "), gain = c.gain })
	end
	local final = #mods > 0 and withMods(f, mods, 1) or f
	local r = compareItem(final)
	r.changes = changes
	r.runeTiers = tiers
	r.added = added
	r.open = open
	r.useful = useful
	r.possible = total
	r.estimated = not have.labelled
	if #mods == 0 then
		r.nothingToDo = "None of the mods it could still roll would help your build."
	end
	return json(r)
end

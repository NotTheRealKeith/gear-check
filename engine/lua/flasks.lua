-- flasks.lua: the verdict for flasks and charms.
--
-- Flasks and charms barely move DPS or toughness, so they are judged on their own numbers:
--   flasks   how much they recover (half on the total, half on the speed) and uses per full flask
--   charms   how long they last and uses per full charm; a different kind of charm does something
--            else entirely, so it gets "DIFFERENT CHARM" instead of a verdict
--
-- Uses: helpers.lua. Used by: compare.lua (compareInSlot).

local pct = GC.lib.helpers.pct

-- How many times a full flask/charm can be used.
local function usesPerFill(d)
	if not d or not d.chargesMax or not d.chargesUsed or d.chargesUsed <= 0 then return 0 end
	return math.floor(d.chargesMax / d.chargesUsed)
end

-- Verdict from the main number's % change and the uses per fill, plus a score for sorting slots.
local function sideVerdict(mainPct, newUses, oldUses)
	if mainPct >= 3 and newUses >= oldUses or newUses > oldUses and mainPct > -3 then return "STRONGER", 10 + mainPct end
	if mainPct <= -3 and newUses <= oldUses or newUses < oldUses and mainPct < 3 then return "WEAKER", -10 + mainPct end
	if math.abs(mainPct) < 3 and newUses == oldUses then return "NO REAL CHANGE", 0 end
	return "TRADE-OFF", mainPct
end

-- Verdict, score and the lines to show for a flask/charm `item` replacing `cur` (nil = empty slot).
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

GC.lib.flasks = { flaskOrCharmVerdict = flaskOrCharmVerdict }

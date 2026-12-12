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

function GC.compare(itemText)
	itemText = itemText:gsub("\r\n", "\n")
	local ok, item = pcall(function() return new("Item"):Item(itemText) end)
	if not ok or not item or not item.base then
		return json({ ok = false, error = "Couldn't read that item. Hover it in game and copy it with Ctrl+C.", detail = tostring(item) })
	end
	local itemsTab = build.itemsTab
	itemsTab:UpdateSockets()
	local calcFunc, base = build.calcsTab:GetMiscCalculator()
	local env = build.calcsTab.mainEnv
	local weaponSet = env and env.weaponSet or itemsTab.activeItemSet.weaponSet

	local results = {}
	for slotName, slot in pairs(itemsTab.slots) do
		if itemsTab:IsItemValidForSlot(item, slotName) and not slot.inactive
			and (not slot.weaponSet or slot.weaponSet == weaponSet) and (slot.weaponSet or slot.shown()) then
			local cur = itemsTab.items[slot.selItemId]
			local output = calcFunc({ repSlotName = slotName, repItem = item }, true)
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
			local dpsP = pct(dpsOf(output), dpsOf(base))
			local ehpP = pct(output.TotalEHP or 0, base.TotalEHP or 0)
			local problems = newProblems(base, output)
			local v, score = verdict(dpsP, ehpP, problems)
			table.insert(results, {
				slot = slot.label or slotName,
				slotName = slotName,
				replacing = cur and cur.name or "empty slot",
				verdict = v, score = score,
				dpsPct = dpsP, ehpPct = ehpP,
				dps = dpsOf(output), dpsBefore = dpsOf(base),
				lifeDiff = (output.Life or 0) - (base.Life or 0),
				esDiff = (output.EnergyShield or 0) - (base.EnergyShield or 0),
				problems = problems,
				changes = changes,
			})
		end
	end
	if #results == 0 then
		return json({ ok = false, item = item.name, error = "This item doesn't fit any slot your build uses (or it's not gear)." })
	end
	table.sort(results, function(a, b) return a.score > b.score end)
	GC.lastItem = item
	GC.lastText = itemText
	if GC_TRAP_PATCHED and item.base.type == "TrapTool" then
		results[1].note = "Trap weapons aren't officially in Path of Building yet, so treat this one as a rough estimate."
	end
	return json({ ok = true, item = item.name, rarity = item.rarity, results = results })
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

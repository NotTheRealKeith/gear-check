-- gear.lua: your current gear, and "I equipped it".
--
--   GC.gear()                       every slot's item, per weapon set, for the inventory screen
--   GC.equipLast(slot)              put the last checked item into a slot (in memory only: PoB2's
--                                   build file is never changed), so later checks compare against it
--   GC.equipText(slot, itemText)    the same for a saved "I equipped it" mark, at start-up
--   GC.summary()                    DPS, life, ES and EHP for the control panel
--
-- Uses: helpers.lua, skills.lua, compare.lua.

local H, S, C = GC.lib.helpers, GC.lib.skills, GC.lib.compare
local json, dpsOf = H.json, H.dpsOf
local skillName, skillGroupForSet, weaponSetCount = S.skillName, S.skillGroupForSet, S.weaponSetCount
local slotIsUsable, charmLimit = C.slotIsUsable, C.charmLimit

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

-- The build's DPS, life, energy shield and toughness, for the control panel.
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

-- What the inventory screen shows for an item.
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

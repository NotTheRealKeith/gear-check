-- gear.lua: your current gear, and "I equipped it".
--
--   GC.gear()                       every slot's item, per weapon set, for the inventory screen
--   GC.equipLast(slot)              put the last checked item into a slot (in memory only: PoB2's
--                                   build file is never changed), so later checks compare against it
--   GC.equipText(slot, itemText)    the same for a saved "I equipped it" mark, at start-up
--   GC.summary()                    your character sheet: attributes, life/ES/mana/spirit, defences,
--                                   resistances, recovery, damage (DPS, life, ES and EHP as before)
--   GC.uniqueRanges(name)           a unique's mod lines with their roll ranges, e.g. "+(60-100) to maximum
--                                   Life", from PoB2's unique list (for Price It; data only, no maths)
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

-- Your character sheet, laid out by the control panel like PoE2's own (app/character_sheet.py).
-- Every number is PoB2's, for the main skill on the main weapon set.
local RESISTS = { "Fire", "Cold", "Lightning", "Chaos" }
function GC.summary()
	local o = build.calcsTab.mainOutput
	local spec = build.spec
	local resists = {}
	for _, name in ipairs(RESISTS) do
		table.insert(resists, { name = name, value = o[name .. "Resist"] or 0,
			total = o[name .. "ResistTotal"] or o[name .. "Resist"] or 0, cap = o[name .. "ResistMax"] or 75 })
	end
	local skill = build.calcsTab.mainEnv.player.mainSkill
	return json({
		-- kept for older callers
		dps = dpsOf(o), life = o.Life, es = o.EnergyShield, ehp = o.TotalEHP,
		-- header
		name = build.buildName, level = build.characterLevel,
		class = spec and spec.curClassName, ascendancy = spec and spec.curAscendClassName,
		str = o.Str, dex = o.Dex, int = o.Int,
		-- the four big numbers
		mana = o.Mana, spirit = o.Spirit, spiritReserved = o.SpiritReserved,
		-- defences
		armour = o.Armour, physReduction = o.PhysicalDamageReduction,
		evasion = o.Evasion, evade = o.EvadeChance, block = o.EffectiveBlockChance or o.BlockChance,
		spellBlock = o.EffectiveSpellBlockChance or o.SpellBlockChance,
		resists = resists,
		resPenalty = tonumber(build.configTab.input.resistancePenalty),
		-- recovery and the rest
		lifeRegen = o.LifeRegenRecovery, esRecharge = o.EnergyShieldRecharge, esDelay = o.EnergyShieldRechargeDelay,
		manaRegen = o.ManaRegenRecovery, manaCost = o.ManaCost, moveSpeed = ((o.EffectiveMovementSpeedMod or 1) - 1) * 100,
		-- damage
		skill = skill and skill.activeEffect and skill.activeEffect.grantedEffect and skill.activeEffect.grantedEffect.name,
		perUse = H.mainSkillShowsAverage(), hitDamage = o.AverageDamage, poisonDps = o.TotalPoisonDPS,
		speed = o.Speed, critChance = o.CritChance, hitChance = o.HitChance or (o.MainHand and o.MainHand.HitChance),
	})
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

-- Price It (app/pricing.py) wants to know which rolls of a unique vary most, and a plain Ctrl+C copy
-- doesn't show the ranges. PoB2's unique list does. Every version of the unique is included.
function GC.uniqueRanges(name)
	local lines = {}
	for key, it in pairs(main.uniqueDB.list) do
		if key == name or key:sub(1, #name + 2) == name .. ", " then
			for _, m in ipairs(it.explicitModLines or {}) do
				if m.line:find("%(%-?[%d%.]+%-%-?[%d%.]+%)") then table.insert(lines, m.line) end
			end
		end
	end
	return json({ ok = #lines > 0, lines = lines })
end

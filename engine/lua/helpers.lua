-- helpers.lua: small shared pieces used by every other engine file.
--
--   json(value)          turn a Lua table into the JSON text Gear Check's Python side reads
--   dpsOf(output)        the DPS PoB2 shows for the main skill
--   mainSkillShowsAverage()  true when that number is damage per use, not per second
--   pct(new, old)        percentage change
--   verdict(dps%, toughness%, problems)   the STRONGER / WEAKER / ... rules
--
-- Loaded by bridge.lua. Other files get these through GC.lib.helpers.

local dkjson  -- PoB2's JSON library; set by GC.init (useJson) once PoB2 is running
local function json(v) return dkjson.encode(v) end
local function useJson(lib) dkjson = lib end

-- Does the current main skill show "Combined Total Damage" instead of DPS? PoB2 does that for
-- skills where one use matters more than hits per second (e.g. Viper Strike: one hit, then a
-- long poison). Their CombinedDPS is only the hit, so it would ignore the poison completely.
-- PoB2 rebuilds mainEnv when onWeaponSet switches skill, so this is right inside it too.
local function mainSkillShowsAverage()
	local env = build and build.calcsTab and build.calcsTab.mainEnv
	local skill = env and env.player and env.player.mainSkill
	if not skill then return false end
	if skill.skillData and skill.skillData.showAverage then return true end
	local set = skill.activeEffect and skill.activeEffect.statSet
	return (set and set.skillFlags and set.skillFlags.showAverage) or false
end

-- The damage number PoB2 shows: "Full DPS" when the build uses it, else the main skill's
-- "Combined Total Damage" (hit + poison/bleed/ignite) for skills PoB2 shows that way,
-- else the main skill's combined DPS.
local function dpsOf(o)
	if o.FullDPS and o.FullDPS > 0 then return o.FullDPS end
	if o.CombinedAvg and o.CombinedAvg > 0 and mainSkillShowsAverage() then return o.CombinedAvg end
	return o.CombinedDPS or o.TotalDPS or 0
end

-- Percentage change from `old` to `new`. From nothing to something counts as +100%.
local function pct(new, old)
	if not old or old == 0 then return (new and new > 0) and 100 or 0 end
	return (new / old - 1) * 100
end

-- The verdict from the damage % and toughness % (EHP) changes, plus a score for sorting slots.
--   STRONGER        damage up 1%+ without toughness down 3%+, or toughness up 3%+ without damage down 1%+
--   WEAKER          the same the other way round
--   NO REAL CHANGE  damage within 1% and toughness within 3%
--   TRADE-OFF       one goes up, the other goes down
-- Warnings (e.g. not enough Strength) turn STRONGER into "STRONGER (but check warnings)".
-- Score: +1 per 1% damage, +0.5 per 1% toughness.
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

GC.lib.helpers = { json = json, useJson = useJson, dpsOf = dpsOf, pct = pct, verdict = verdict,
	mainSkillShowsAverage = mainSkillShowsAverage }

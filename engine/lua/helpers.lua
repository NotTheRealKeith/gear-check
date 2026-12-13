-- helpers.lua: small shared pieces used by every other engine file.
--
--   json(value)          turn a Lua table into the JSON text Gear Check's Python side reads
--   dpsOf(output)        the DPS PoB2 shows for the main skill
--   pct(new, old)        percentage change
--   verdict(dps%, toughness%, problems)   the STRONGER / WEAKER / ... rules
--
-- Loaded by bridge.lua. Other files get these through GC.lib.helpers.

local dkjson  -- PoB2's JSON library; set by GC.init (useJson) once PoB2 is running
local function json(v) return dkjson.encode(v) end
local function useJson(lib) dkjson = lib end

-- The damage number PoB2 shows: "Full DPS" when the build uses it, else the main skill's DPS.
local function dpsOf(o)
	if o.FullDPS and o.FullDPS > 0 then return o.FullDPS end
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

GC.lib.helpers = { json = json, useJson = useJson, dpsOf = dpsOf, pct = pct, verdict = verdict }

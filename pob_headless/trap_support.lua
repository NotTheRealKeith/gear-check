-- Experimental: PoB2 (Dec 2026 dev) has trap weapon base data but doesn't load it yet.
-- This teaches it about trap weapons ("TrapTool") so Gear Check can compare them.
-- Nothing on disk is changed; PoB2's Data.lua is patched in memory as it loads.
-- Once PoB2 supports trap weapons itself, this does nothing.
local rawLoadfile = loadfile
loadfile = function(name, ...)
	if type(name) == "string" and name:gsub("\\", "/"):match("Modules/Data%.lua$") then
		local f = io.open(name, "rb")
		if not f then return rawLoadfile(name, ...) end
		local src = f:read("*a")
		f:close()
		local bases = io.open("Data/Bases/traptool.lua", "rb")
		if bases then
			bases:close()
			if not src:find('"traptool"', 1, true) then
				src = src:gsub('"incursionlimb"%s*\n}', '"incursionlimb",\n\t"traptool"\n}', 1)
				GC_TRAP_PATCHED = true
			end
			if not src:find('%["TrapTool"%]') then
				src = src:gsub('(%["Talisman"%] = %b{},)', '%1\n\t["TrapTool"] = { oneHand = false, melee = false, flag = "TrapTool", label = "Trap" },', 1)
			end
		end
		return loadstring(src, "@" .. name)
	end
	return rawLoadfile(name, ...)
end

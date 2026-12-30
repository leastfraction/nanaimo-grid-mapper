-- Copyright (c) 2026 Jason Donnelly (leastfraction)
-- SPDX-License-Identifier: MIT
-- Minimal reader for an exported Nanaimo game world.

local json = require("json")

local map = {}

local function read_file(path)
  local handle, err = io.open(path, "rb")
  if not handle then
    error(err or ("Could not open " .. path))
  end
  local text = handle:read("*a")
  handle:close()
  return text
end

function map.load(folder)
  folder = folder:gsub("\\", "/")
  local world = json.decode(read_file(folder .. "/game-world.json"))
  if world.schemaVersion ~= 1 and world.schemaVersion ~= 2 then
    error("Unsupported schemaVersion " .. tostring(world.schemaVersion))
  end
  local rooms, views, paths = {}, {}, {}
  for _, room in ipairs(world.rooms or {}) do
    rooms[room.id] = room
    for _, view in ipairs(room.views or {}) do
      views[view.id] = view
      view.room = room.id
    end
  end
  for _, path in ipairs(world.paths or {}) do
    paths[path.id] = path
  end
  world.folder = folder
  world.roomsById = rooms
  world.viewsById = views
  world.pathsById = paths
  return world
end

function map.asset(world, relative)
  if not relative then
    return nil
  end
  return world.folder .. "/" .. relative
end

function map.to_screen(point, width, height)
  if not point then
    return nil
  end
  return point[1] * width, point[2] * height
end

return map

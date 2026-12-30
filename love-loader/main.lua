-- Copyright (c) 2026 Jason Donnelly (leastfraction)
-- SPDX-License-Identifier: MIT
-- Example LÖVE reader. Game logic stays in the real game.
-- View IDs stay stable so a later cinemagraph can attach to a view,
-- the way North Wind attaches a sprite-sheet patch to a still room image.

local map = require("map")

local world
local poster
local room
local view_index = 1
local photo
local status = ""

local function load_image(path)
  if not path then
    return nil
  end
  local handle = io.open(path, "rb")
  if not handle then
    return nil
  end
  local data = handle:read("*a")
  handle:close()
  local filedata = love.filesystem.newFileData(data, path)
  local ok, image = pcall(love.graphics.newImage, filedata)
  if ok then
    return image
  end
  return nil
end

local function current_view()
  if not room or not room.views or #room.views == 0 then
    return nil
  end
  return room.views[view_index]
end

local function load_current_photo()
  photo = nil
  local view = current_view()
  if view then
    photo = load_image(map.asset(world, view.file))
  end
end

local function show_room(room_id, arrival_bearing)
  room = world.roomsById[room_id]
  view_index = 1
  if room and room.views and arrival_bearing and #room.views > 0 then
    local best, best_delta = 1, 999
    for index, view in ipairs(room.views) do
      if view.headingDeg then
        local delta = math.abs((view.headingDeg - arrival_bearing + 180) % 360 - 180)
        if delta < best_delta then
          best, best_delta = index, delta
        end
      end
    end
    view_index = best
  end
  load_current_photo()
  if room then
    status = room.name .. "  " .. tostring(room.fast_travel or "")
  end
end

function love.load(args)
  local folder = "world"
  local check_mode = false
  for _, value in ipairs(args or {}) do
    if value == "--check" then
      check_mode = true
    elseif not value:match("^%-") then
      folder = value
    end
  end
  world = map.load(folder)
  poster = load_image(map.asset(world, world.mapImage and world.mapImage.file))
  show_room(world.startRoom)
  if check_mode then
    local rooms, views = 0, 0
    for _ in pairs(world.roomsById) do
      rooms = rooms + 1
    end
    for _ in pairs(world.viewsById) do
      views = views + 1
    end
    print(string.format(
      "loaded rooms=%d views=%d paths=%d start=%s poster=%s",
      rooms,
      views,
      #(world.paths or {}),
      tostring(world.startRoom),
      poster and "yes" or "no"
    ))
    love.event.quit(0)
  end
end

function love.draw()
  local width, height = love.graphics.getDimensions()
  if poster then
    local scale = math.min((width - 360) / poster:getWidth(), (height - 40) / poster:getHeight())
    love.graphics.draw(poster, 10, 10, 0, scale, scale)
    for _, item in ipairs(world.rooms) do
      if item.map then
        local x, y = map.to_screen(item.map, poster:getWidth() * scale, poster:getHeight() * scale)
        love.graphics.setColor(1, 0.7, 0.3)
        love.graphics.circle("fill", 10 + x, 10 + y, 5)
        love.graphics.setColor(1, 1, 1)
      end
    end
  end
  love.graphics.print(status, width - 340, 16)
  if room then
    love.graphics.print("fast travel: " .. tostring(room.fast_travel), width - 340, 40)
    local view = current_view()
    if view then
      love.graphics.print(view.id .. "  " .. tostring(view.headingDeg) .. " deg", width - 340, 64)
    end
    local y = 96
    for _, exit in ipairs(room.exits or {}) do
      love.graphics.print(
        string.format("%s  %.1f deg  %s", exit.label or exit.direction or "", exit.bearingDeg or 0, exit.to),
        width - 340,
        y
      )
      y = y + 22
    end
  end
  if photo then
    love.graphics.draw(photo, width - 340, 220, 0, 300 / photo:getWidth(), 200 / photo:getHeight())
  end
  love.graphics.print("Click a room marker. Left/Right change view. Click an exit to walk.", 10, height - 24)
end

function love.mousepressed(x, y)
  if not poster then
    return
  end
  local width, height = love.graphics.getDimensions()
  local scale = math.min((width - 360) / poster:getWidth(), (height - 40) / poster:getHeight())
  for _, item in ipairs(world.rooms) do
    if item.map then
      local rx, ry = map.to_screen(item.map, poster:getWidth() * scale, poster:getHeight() * scale)
      local dx, dy = x - (10 + rx), y - (10 + ry)
      if dx * dx + dy * dy <= 100 then
        show_room(item.id)
        return
      end
    end
  end
  if room and x > width - 340 then
    local exit_y = 96
    for _, exit in ipairs(room.exits or {}) do
      if y >= exit_y and y <= exit_y + 20 then
        show_room(exit.to, exit.arrivalBearingDeg)
        return
      end
      exit_y = exit_y + 22
    end
  end
end

function love.keypressed(key)
  if not room or not room.views or #room.views == 0 then
    return
  end
  if key == "right" then
    view_index = view_index % #room.views + 1
  elseif key == "left" then
    view_index = (view_index - 2) % #room.views + 1
  else
    return
  end
  load_current_photo()
end

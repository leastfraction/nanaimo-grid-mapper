-- Copyright (c) 2026 Jason Donnelly (leastfraction)
-- SPDX-License-Identifier: MIT
-- Minimal JSON decoder for the exported game world.

local json = {}

local function skip(text, index)
  local _, stop = text:find("^[ \n\r\t]*", index)
  return (stop or index - 1) + 1
end

local parse_value

local function parse_string(text, index)
  index = index + 1
  local parts = {}
  while index <= #text do
    local char = text:sub(index, index)
    if char == '"' then
      return table.concat(parts), index + 1
    elseif char == "\\" then
      local nxt = text:sub(index + 1, index + 1)
      local map = { ['"'] = '"', ["\\"] = "\\", ["/"] = "/", b = "\b", f = "\f", n = "\n", r = "\r", t = "\t" }
      parts[#parts + 1] = map[nxt] or nxt
      index = index + 2
    else
      parts[#parts + 1] = char
      index = index + 1
    end
  end
  error("Unclosed JSON string")
end

local function parse_number(text, index)
  local token = text:match("^-?%d+%.?%d*[eE]?[%+%-]?%d*", index)
  if not token then
    error("Bad JSON number")
  end
  return tonumber(token), index + #token
end

local function parse_array(text, index)
  local result = {}
  index = skip(text, index + 1)
  if text:sub(index, index) == "]" then
    return result, index + 1
  end
  while true do
    local value
    value, index = parse_value(text, index)
    result[#result + 1] = value
    index = skip(text, index)
    local char = text:sub(index, index)
    if char == "]" then
      return result, index + 1
    elseif char ~= "," then
      error("Bad JSON array")
    end
    index = skip(text, index + 1)
  end
end

local function parse_object(text, index)
  local result = {}
  index = skip(text, index + 1)
  if text:sub(index, index) == "}" then
    return result, index + 1
  end
  while true do
    if text:sub(index, index) ~= '"' then
      error("Bad JSON object key")
    end
    local key
    key, index = parse_string(text, index)
    index = skip(text, index)
    if text:sub(index, index) ~= ":" then
      error("Bad JSON object")
    end
    local value
    value, index = parse_value(text, skip(text, index + 1))
    result[key] = value
    index = skip(text, index)
    local char = text:sub(index, index)
    if char == "}" then
      return result, index + 1
    elseif char ~= "," then
      error("Bad JSON object")
    end
    index = skip(text, index + 1)
  end
end

parse_value = function(text, index)
  index = skip(text, index)
  local char = text:sub(index, index)
  if char == '"' then
    return parse_string(text, index)
  elseif char == "{" then
    return parse_object(text, index)
  elseif char == "[" then
    return parse_array(text, index)
  elseif char == "t" and text:sub(index, index + 3) == "true" then
    return true, index + 4
  elseif char == "f" and text:sub(index, index + 4) == "false" then
    return false, index + 5
  elseif char == "n" and text:sub(index, index + 3) == "null" then
    return nil, index + 4
  else
    return parse_number(text, index)
  end
end

function json.decode(text)
  local value = parse_value(text, 1)
  return value
end

return json

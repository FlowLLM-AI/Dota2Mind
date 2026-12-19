-- Standalone smoke test. Dota's Lua sandbox has its own HTTP API.
local http = require("socket.http")
local socket = require("socket")
local ltn12 = require("ltn12")
http.TIMEOUT = 2
local samples = {}
for seq = 1, 100 do
    for bot = 0, 9 do
        local payload = string.format('{"bot":%d,"seq":%d}', bot, seq)
        local chunks = {}
        local start = socket.gettime()
        local ok, status = http.request {
            url = "http://127.0.0.1:4101/",
            method = "POST",
            headers = {["content-type"]="application/json", ["content-length"]=#payload},
            source = ltn12.source.string(payload), sink = ltn12.sink.table(chunks),
        }
        assert(ok and status == 200 and table.concat(chunks) == payload, tostring(status))
        samples[#samples + 1] = 1000 * (socket.gettime() - start)
    end
end
table.sort(samples)
print(string.format("LuaSocket -> Rust: %d sequential echoes, p50=%.3f p95=%.3f p99=%.3f ms",
    #samples, samples[500], samples[950], samples[990]))

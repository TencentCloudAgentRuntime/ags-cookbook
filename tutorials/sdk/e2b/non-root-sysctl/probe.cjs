// Snapshot the application process at startup, before handling any requests.
const fs = require("node:fs");
const http = require("node:http");
const read = path => fs.readFileSync(path, "utf8").trim();
const status = read("/proc/self/status");
const field = name => status.split("\n").find(line => line.startsWith(name + ":")).split(/\s+/)[1];
const snapshot = JSON.stringify({
  pid: process.pid,
  uid: process.getuid(),
  euid: process.geteuid(),
  permitted: field("CapPrm"),
  effective: field("CapEff"),
  "vm.max_map_count": read("/proc/sys/vm/max_map_count"),
  "fs.inotify.max_user_watches": read("/proc/sys/fs/inotify/max_user_watches"),
});
http.createServer((req, res) => {
  res.writeHead(200, {"Content-Type": "application/json"});
  res.end(snapshot);
}).listen(8080, "0.0.0.0");

// Launch the unmodified Node-RED runtime with no editor, HTTP server or telemetry.
// Only a single TCP destination is permitted during this temporary rehearsal.
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const [directory, mode, target] = process.argv.slice(2);
if (!/^\/tmp\/ow-nodered-[a-zA-Z0-9_-]+\/(memory|file|checkpoint)$/.test(directory) ||
    directory !== process.cwd() || path.basename(directory) !== mode ||
    !/^[0-9]+$/.test(target) || +target<1024 || +target>65535) throw Error("Lab only");
const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function(...args) {
    const call = Array.isArray(args[0]) ? args[0] : args;
    const [opts, host] = typeof call[0] === "object" ? [call[0], call[0].host] : [{port:call[0]}, call[1]];
    if (host !== "127.0.0.1" || +opts.port !== +target || opts.path) throw Error("Unexpected socket");
    return connect.apply(this, args);
};
const RED = require(path.join(process.env.NODE_PATH, "node-red"));
const settings = {
    userDir: directory, flowFile:"flows.json", httpAdminRoot:false, httpNodeRoot:false,
    disableEditor:true, functionExternalModules:false, telemetry:{enabled:false, locked:true},
    externalModules:{autoInstall:false, modules:{allowInstall:false},palette:{allowInstall:false}},
    logging:{console:{level:"warn",metrics:false,audit:false}}
};
if (mode === "file") settings.contextStorage = {
    default:{module:"localfilesystem",config:{flushInterval:1}}
};
if (mode === "checkpoint") settings.contextStorage = {
    default: "ram", ram:{module:"memory"}, disk:{module:"localfilesystem", config:{cache:false}}
};
RED.init(settings);
RED.hooks.add("onSend", function(events) {
    for (const {source,msg} of events) {
        if (source.node.type === "function") {
            fs.appendFileSync("observed.jsonl", JSON.stringify(msg.payload)+"\n");
        }
    }
});
process.once("SIGTERM", async ()=>{
    try { await RED.stop(); process.exit(0); }
    catch (err) { console.error(err); process.exit(2); }
});
RED.start().catch(error=>{console.error(error);process.exit(1);});

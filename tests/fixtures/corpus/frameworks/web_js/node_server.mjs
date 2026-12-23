import { createServer } from "node:http";
import https from "https";
import net from "node:net";

const server = createServer((req, res) => res.end("ok"));
server.listen(8080);
https.createServer({ key, cert }, handler).listen(8443);
net.createServer(socket => socket.end());

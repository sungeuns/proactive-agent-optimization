"use strict";
const path = require("node:path");
const { createRequire } = require("node:module");

function start(args) {
  const [flag, file] = args;
  if (
    args.length !== 2 ||
    flag !== "--catalog" ||
    !path.isAbsolute(file) ||
    /^[/\\]{2}/.test(file)
  )
    throw new Error();

  const load = createRequire(
    path.resolve(__dirname, "../../artifacts/stream/package.json"),
  );
  const { z } = load("zod");
  const { McpServer } = load("@modelcontextprotocol/server");
  const { serveStdio, StdioServerTransport } = load(
    "@modelcontextprotocol/server/stdio",
  );
  const { openCatalog } = require("../../tools/snapshot.cjs");
  const lookup = openCatalog(file);
  const keys = {
    sku: z.string().regex(/^(?!\.{1,2}$)[A-Za-z0-9_.-]{1,64}$/),
    currency: z.enum(["KRW", "USD"]),
  };
  const outputSchema = z.strictObject({
    ...keys,
    status: z.enum([
      "ready",
      "sold_out",
      "expired",
      "unknown",
      "invalid",
      "stale",
    ]),
    version: z.int().positive().nullable(),
    observed_at: z.int().nullable(),
    valid_until: z.int().nullable(),
    total: z.int().positive().nullable(),
  });

  // SDK validation errors can quote extra argument names, unknown tools or
  // exception text. Cover failures before the handler as well as inside it.
  class PublicStdio extends StdioServerTransport {
    send(message) {
      if (message.error) {
        return super.send({
          jsonrpc: "2.0",
          id: message.id,
          error: { code: message.error.code, message: "Request rejected" },
        });
      }
      if (message.result?.isError) {
        const { resultType, _meta } = message.result;
        return super.send({
          jsonrpc: "2.0",
          id: message.id,
          result: {
            resultType,
            _meta,
            isError: true,
            content: [{ type: "text", text: "Request rejected" }],
          },
        });
      }
      return super.send(message);
    }
  }

  serveStdio(
    () => {
      const server = new McpServer({
        name: "offerwatch-catalog",
        version: "1.0.0",
      });
      server.registerTool(
        "offerwatch_get",
        {
          description:
            "Read a single published SKU. Only ready has a payable total in minor units. Times are epoch seconds. No watch or authorization.",
          annotations: { readOnlyHint: true, openWorldHint: false },
          inputSchema: z.strictObject(keys),
          outputSchema,
        },
        async ({ sku, currency }) => {
          const result = outputSchema.parse(lookup(sku, currency));
          if (
            result.sku !== sku ||
            result.currency !== currency ||
            (result.status === "ready") !== (result.total !== null)
          )
            throw new Error();
          return {
            structuredContent: result,
            content: [{ type: "text", text: JSON.stringify(result) }],
          };
        },
      );
      return server;
    },
    { transport: new PublicStdio(), legacy: "serve" },
  );
}

try {
  start(process.argv.slice(2));
} catch {
  console.error(
    "Catalog server unavailable. Expected --catalog ABSOLUTE_PATH and local SDKs.",
  );
  process.exitCode = 2;
}

import { execFile } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execute = promisify(execFile);
const here = dirname(fileURLToPath(import.meta.url));
const targetPattern = /^[a-z][a-z0-9_]{0,47}$/;
const idPattern = /^[a-f0-9]{16}$/;
const help = "/resil run <target> [live|offline] · /resil status [run-id] · /resil digest [run-id] · /resil resume <run-id>";

function parse(body) {
  const [verb, value, mode, extra] = body.trim().split(/\s+/);
  if (verb === "run" && targetPattern.test(value ?? "") && !extra && [undefined, "live", "offline"].includes(mode)) {
    return [verb, value, mode ?? (value === "mil_std_1553b" ? "offline" : "live")];
  }
  if (["status", "digest", "resume"].includes(verb) && !mode &&
      ((verb !== "resume" && !value) || idPattern.test(value ?? ""))) {
    return value ? [verb, value] : [verb];
  }
  return null;
}

function intakeArgs(input) {
  const { target, part, file } = input;
  if (!targetPattern.test(target ?? "") || Boolean(part) === Boolean(file)) {
    throw new Error("Provide a target and one catalog part or inbox filename.");
  }
  if (part && !/^[a-z0-9-]{1,40}$/i.test(part)) throw new Error("Invalid part number.");
  if (file && !/^[\w .-]{1,100}\.(?:pdf|md|txt)$/i.test(file)) throw new Error("Invalid inbox filename.");
  return ["intake", target, part ? "--part" : "--file", part ?? file];
}

export default {
  id: "resil-lab",
  name: "ReSil Lab",
  description: "Isolated ReSil intake, workflow, and verification status.",
  register(api) {
    const config = api.pluginConfig ?? {};
    const env = { ...process.env, PYTHONUTF8: "1" };
    delete env.OPENAI_API_KEY;
    delete env.RESIL_OPENAI_TOKEN;
    const repo = config.repo ?? env.RESIL_REPO;
    if (repo) env.RESIL_REPO = repo;
    const worker = join(repo ? join(repo, "openclaw_integration") : here, "lab.py");
    if (config.state) env.RESIL_LAB_STATE = config.state;
    const python = config.python ?? (process.platform === "win32" ? "python" : "python3");
    const call = async (args, signal) => {
      try {
        const { stdout } = await execute(python, [worker, ...args],
          { env, windowsHide: true, timeout: args[0] === "worker" ? 0 : 90_000, signal });
        return stdout.trim();
      } catch (error) {
        throw new Error(error.stderr?.trim().split("\n").at(-1) || "ReSil worker command did not complete.");
      }
    };
    let timer;
    let active;
    let controller;
    const tick = () => {
      if (active) return;
      controller = new AbortController();
      active = call(["worker"], controller.signal)
        .catch((error) => api.logger.warn(`ReSil service: ${error.message}`))
        .finally(() => { active = undefined; });
    };

    api.registerService({
      id: "resil-lab-worker",
      start() {
        timer = setInterval(tick, 2500);
        tick();
      },
      async stop() {
        clearInterval(timer);
        controller?.abort();
        await active;
      },
    });

    api.registerCommand({
      name: "resil",
      description: "Queue a ReSil run or inspect verification results.",
      acceptsArgs: true,
      requireAuth: true,
      requiredScopes: ["operator.admin"],
      async handler(ctx) {
        const args = parse(ctx.args ?? "");
        if (!args) return { text: help };
        try {
          const text = await call(args);
          return { text: args[0] === "run" ? `${text}\nUse /resil status for the live gate matrix.` : text };
        } catch (error) {
          return { text: error.message };
        }
      },
    });

    const rpc = (name, scope, argsFor) => api.registerGatewayMethod(name, async ({ params, respond }) => {
      try {
        const args = argsFor(params);
        if (!args) {
          respond(false, undefined, { code: "INVALID_REQUEST", message: "Invalid ReSil request" });
          return;
        }
        respond(true, { text: await call(args) });
      } catch (error) {
        respond(false, undefined, { code: "UNAVAILABLE", message: error.message });
      }
    }, { scope });
    rpc("resil.status", "operator.read", ({ id } = {}) =>
      id === undefined ? ["status"] : (typeof id === "string" && idPattern.test(id) ? ["status", id] : null));
    rpc("resil.run", "operator.admin", ({ target, mode } = {}) =>
      typeof target === "string" && targetPattern.test(target) && ["live", "offline"].includes(mode)
        ? ["run", target, mode] : null);

    api.registerTool({
      name: "resil_intake",
      label: "ReSil public intake",
      description: "Draft a port contract from a catalog chip or a public file staged in the ReSil inbox.",
      parameters: {
        type: "object", required: ["target"], additionalProperties: false,
        properties: { target: { type: "string" }, part: { type: "string" }, file: { type: "string" } },
      },
      async execute(_toolCallId, input) {
        return { content: [{ type: "text", text: await call(intakeArgs(input)) }] };
      },
    }, { optional: true });
  },
};

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const Module = require("node:module");
const { promisify } = require("node:util");
const childProcess = require("node:child_process");

test("Explorer commands target clicked files, view is read-only, palette uses active file", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "vault-test-"));
  const commands = new Map();
  const providers = new Map();
  const errors = [];
  const shown = [];
  const documents = [];
  const uri = (scheme, filename, query = "") => ({
    scheme, fsPath: filename, path: filename, toString: () => scheme + ":" + filename + "?" + query
  });
  const active = uri("file", path.join(root, "active.txt"));
  const clicked = uri("file", path.join(root, "clicked.txt"));
  const encrypted = uri("file", clicked.fsPath + ".gpg");
  const mock = {
    Uri: { file: filename => uri("file", filename), from: value => uri(value.scheme, value.path, value.query) },
    commands: { registerCommand: (id, callback) => { commands.set(id, callback); return {}; } },
    workspace: {
      textDocuments: documents,
      getConfiguration: () => ({ get: (_name, fallback) => fallback }),
      registerTextDocumentContentProvider: (scheme, provider) => { providers.set(scheme, provider); return {}; },
      openTextDocument: async target => ({
        uri: target,
        content: target.scheme === "file" ? await fs.readFile(target.fsPath, "utf8") :
          providers.get(target.scheme).provideTextDocumentContent(target)
      })
    },
    window: {
      activeTextEditor: { document: { uri: active } },
      showTextDocument: async document => { shown.push(document); },
      showErrorMessage: message => { errors.push(message); },
      showInformationMessage: () => {}
    }
  };
  const load = Module._load;
  const original = childProcess.execFile;
  let mutate = false;
  function fake() {}
  fake[promisify.custom] = async (_program, args) => {
    const input = args.at(-1);
    const bytes = await fs.readFile(input);
    const result = args.includes("--symmetric") ? Buffer.concat([Buffer.from("cipher:"), bytes]) : bytes.subarray(7);
    if (mutate && args.includes("--symmetric")) await fs.writeFile(clicked.fsPath, "changed");
    if (args.includes("--output")) await fs.writeFile(args[args.indexOf("--output") + 1], result);
    return { stdout: result, stderr: "" };
  };
  try {
    childProcess.execFile = fake;
    Module._load = function (id, ...args) {
      return id === "vscode" ? mock : load.call(this, id, ...args);
    };
    require("../out/extension.js").activate({ subscriptions: [] });
    Module._load = load;
    await fs.writeFile(active.fsPath, "unrelated");
    await fs.writeFile(clicked.fsPath, "example");
    await commands.get("gpg-vault.encryptFile")(clicked);
    assert.equal(await fs.readFile(active.fsPath, "utf8"), "unrelated");
    await assert.rejects(fs.stat(clicked.fsPath), { code: "ENOENT" });
    assert.equal(await fs.readFile(encrypted.fsPath, "utf8"), "cipher:example");
    await commands.get("gpg-vault.viewFile")(encrypted);
    assert.equal(shown.at(-1).uri.scheme, "gpg-vault-view");
    assert.equal(shown.at(-1).content, "example");
    await assert.rejects(fs.stat(clicked.fsPath), { code: "ENOENT" });
    await commands.get("gpg-vault.decryptFile")(encrypted);
    assert.equal(await fs.readFile(clicked.fsPath, "utf8"), "example");
    assert.equal(await fs.readFile(encrypted.fsPath, "utf8"), "cipher:example");
    assert.deepEqual(errors, []);
    // Refuse to delete a source that changed during encryption.
    mutate = true;
    await commands.get("gpg-vault.encryptFile")(clicked);
    assert.equal(await fs.readFile(clicked.fsPath, "utf8"), "changed");
    assert.equal(await fs.readFile(encrypted.fsPath, "utf8"), "cipher:example");
    assert.equal(errors.length, 1);
    mutate = false;
    await commands.get("gpg-vault.encryptFile")();
    assert.equal(await fs.readFile(active.fsPath + ".gpg", "utf8"), "cipher:unrelated");
    // Explicit invalid target never falls back to the active editor.
    await commands.get("gpg-vault.decryptFile")(uri("untitled", "invalid"));
    assert.equal(errors.length, 2);
  } finally {
    Module._load = load;
    childProcess.execFile = original;
    await fs.rm(root, { recursive: true, force: true });
  }
});

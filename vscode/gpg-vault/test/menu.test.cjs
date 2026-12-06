const test = require("node:test");
const assert = require("node:assert/strict");
const manifest = require("../package.json");

test("Explorer menu regexes distinguish encrypted and ordinary file extensions", () => {
  const menus = manifest.contributes.menus["explorer/context"];
  const commands = new Set(manifest.contributes.commands.map(command => command.command));
  for (const menu of menus) {
    assert.ok(commands.has(menu.command));
    assert.ok(menu.when.includes("resourceScheme == file && !explorerResourceIsFolder"));
  }
  for (const extension of [".gpg", ".GPG", ".GpG", ".json", ".gpgx", ""]) {
    const visible = menus.filter(menu => {
      const match = menu.when.match(/resourceExtname =~ \/(.*)\/i$/);
      assert.ok(match);
      return new RegExp(match[1], "i").test(extension);
    }).map(menu => menu.command).sort();
    assert.deepEqual(visible, extension.toLowerCase() === ".gpg"
      ? ["gpg-vault.decryptFile", "gpg-vault.viewFile"]
      : ["gpg-vault.encryptFile"]);
  }
});

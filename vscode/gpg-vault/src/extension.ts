import * as vscode from "vscode";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import * as fs from "node:fs/promises";
import * as os from "node:os";
import * as path from "node:path";
import { randomBytes } from "node:crypto";

const execFileAsync = promisify(execFile);

type GpgOperation = "encrypt" | "decrypt";

async function withPrivateTempDirectory<T>(
  callback: (directory: string) => Promise<T>
): Promise<T> {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), "vscode-gpg-vault-"));
  try {
    await fs.chmod(directory, 0o700).catch(() => undefined);
    return await callback(directory);
  } finally {
    await fs.rm(directory, { recursive: true, force: true });
  }
}

function gpgExecutable(): string {
  return vscode.workspace.getConfiguration("gpg-vault").get<string>("gpgPath", "gpg");
}

async function runGpg(
  operation: GpgOperation,
  input: string,
  output: string
): Promise<void> {
  const args =
    operation === "encrypt"
      ? ["--quiet", "--symmetric", "--armor", "--cipher-algo", "AES256", "--output", output, input]
      : ["--quiet", "--decrypt", "--output", output, input];

  try {
    await execFileAsync(gpgExecutable(), args, {
      windowsHide: true,
      timeout: 120_000,
      maxBuffer: 1024 * 1024
    });
  } catch (error) {
    const details = error as NodeJS.ErrnoException & { stderr?: string };
    const stderr = details.stderr?.trim();
    if (details.code === "ENOENT") {
      throw new Error(`GPG executable not found: ${gpgExecutable()}`);
    }
    throw new Error(stderr || details.message || "GPG operation failed.");
  }
}

async function transformBytes(
  operation: GpgOperation,
  input: Buffer
): Promise<Buffer> {
  return withPrivateTempDirectory(async (directory) => {
    const inputPath = path.join(directory, "input");
    const outputPath = path.join(directory, "output");
    await fs.writeFile(inputPath, input, { mode: 0o600 });
    await runGpg(operation, inputPath, outputPath);
    return fs.readFile(outputPath);
  });
}

async function verifyPlaintext(
  filePath: string,
  expected: Buffer,
  expectedInfo: Awaited<ReturnType<typeof fs.stat>>
): Promise<void> {
  const info = await fs.lstat(filePath);
  if (!info.isFile() || info.nlink !== 1 || info.dev !== expectedInfo.dev ||
      info.ino !== expectedInfo.ino || info.size !== expected.length ||
      info.mtimeMs !== expectedInfo.mtimeMs ||
      !(await fs.readFile(filePath)).equals(expected)) {
    throw new Error("Plaintext changed or is not a single regular file; encryption cancelled.");
  }
}

async function securelyDeletePlaintext(
  filePath: string,
  expected: Buffer,
  expectedInfo: Awaited<ReturnType<typeof fs.stat>>
): Promise<void> {
  await verifyPlaintext(filePath, expected, expectedInfo);
  const handle = await fs.open(filePath, "r+");
  try {
    const info = await handle.stat();
    if (info.dev !== expectedInfo.dev || info.ino !== expectedInfo.ino ||
        info.nlink !== 1 || !(await handle.readFile()).equals(expected)) {
      throw new Error("Plaintext changed; it was not removed.");
    }
    // Wiping is best-effort, but only after verifying the actual opened file.
    try {
      for (let position = 0; position < expected.length;) {
        const data = randomBytes(Math.min(64 * 1024, expected.length - position));
        const result = await handle.write(data, 0, data.length, position);
        if (!result.bytesWritten) throw new Error("Could not overwrite plaintext.");
        position += result.bytesWritten;
      }
      await handle.sync();
    } catch {
      // The encrypted copy exists; physical erasure cannot be guaranteed.
    }
    const current = await fs.lstat(filePath);
    if (current.dev !== info.dev || current.ino !== info.ino || current.nlink !== 1) {
      throw new Error("Plaintext path changed; replacement was not removed.");
    }
    await fs.unlink(filePath);
  } finally {
    await handle.close();
  }
}

function fileTarget(uri?: vscode.Uri): vscode.Uri {
  const target = uri ?? vscode.window.activeTextEditor?.document.uri;
  if (!target || target.scheme !== "file") {
    throw new Error("Select or open a local file.");
  }
  return target;
}

function openDocument(uri: vscode.Uri): vscode.TextDocument | undefined {
  return vscode.workspace.textDocuments.find(document =>
    document.uri.scheme === "file" && document.uri.fsPath === uri.fsPath
  );
}

async function regularFile(filePath: string): Promise<Awaited<ReturnType<typeof fs.stat>>> {
  const info = await fs.lstat(filePath);
  if (!info.isFile()) throw new Error("Select a regular file, not a directory or symbolic link.");
  return info;
}

async function saveTarget(uri: vscode.Uri): Promise<void> {
  const document = openDocument(uri);
  if (document?.isDirty && !(await document.save())) {
    throw new Error("Could not save the selected file; operation cancelled.");
  }
}

const VIEW_SCHEME = "gpg-vault-view";
const views = new Map<string, string>();

async function viewFile(uri?: vscode.Uri): Promise<void> {
  const target = fileTarget(uri);
  if (!target.fsPath.toLowerCase().endsWith(".gpg")) {
    throw new Error("Select a .gpg file.");
  }
  if (openDocument(target)?.isDirty) {
    throw new Error("Save the encrypted file before viewing it.");
  }
  await regularFile(target.fsPath);
  const ciphertext = await fs.readFile(target.fsPath);
  // Capture plaintext directly from GPG rather than staging it on disk.
  let output: Buffer;
  try {
    const result = await execFileAsync(gpgExecutable(), ["--quiet", "--decrypt", target.fsPath], {
      encoding: "buffer", windowsHide: true, timeout: 120_000, maxBuffer: 16 * 1024 * 1024
    });
    output = result.stdout;
  } catch {
    // execFile errors can contain partial decrypted stdout. Never display them.
    throw new Error("Could not decrypt file for viewing (GPG failure or 16 MiB limit).");
  }
  let content: string;
  try {
    content = new TextDecoder("utf-8", { fatal: true }).decode(output);
  } catch {
    throw new Error("Read-only viewing requires UTF-8 text.");
  } finally {
    output.fill(0);
  }
  const view = vscode.Uri.from({
    scheme: VIEW_SCHEME, path: target.path.slice(0, -4),
    query: randomBytes(16).toString("hex")
  });
  const key = view.toString();
  views.set(key, content);
  try {
    const document = await vscode.workspace.openTextDocument(view);
    await vscode.window.showTextDocument(document, { preview: true });
  } finally {
    // The editor owns its read-only document now; retain no extra copy.
    views.delete(key);
  }
}

async function showFailure(action: () => Promise<void>): Promise<void> {
  try {
    await action();
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    void vscode.window.showErrorMessage(`GPG Vault: ${message}`);
  }
}

async function encryptFile(uri?: vscode.Uri): Promise<void> {
  const target = fileTarget(uri);
  const sourcePath = target.fsPath;
  if (sourcePath.toLowerCase().endsWith(".gpg")) {
    throw new Error("The selected file already has a .gpg suffix.");
  }
  const encryptedPath = `${sourcePath}.gpg`;

  await saveTarget(target);
  const plaintextInfo = await regularFile(sourcePath);
  if (plaintextInfo.nlink !== 1) throw new Error("Cannot encrypt a hard-linked file.");
  const plaintext = await fs.readFile(sourcePath);
  const afterReadInfo = await fs.stat(sourcePath);
  if (
    plaintextInfo.dev !== afterReadInfo.dev ||
    plaintextInfo.ino !== afterReadInfo.ino ||
    plaintextInfo.size !== afterReadInfo.size ||
    plaintextInfo.mtimeMs !== afterReadInfo.mtimeMs
  ) {
    throw new Error("Plaintext file changed while being read; encryption was cancelled.");
  }
  const ciphertext = await transformBytes("encrypt", plaintext);
  if (openDocument(target)?.isDirty) throw new Error("Plaintext has unsaved changes; encryption cancelled.");
  await verifyPlaintext(sourcePath, plaintext, plaintextInfo);

  // Stage the ciphertext beside the destination so the final operation stays
  // on the same filesystem. Rename atomically replaces an existing encrypted
  // file without prompting, or creates it when it does not yet exist.
  const temporaryPath = path.join(
    path.dirname(encryptedPath),
    `.${path.basename(encryptedPath)}.${Date.now()}.${Math.random().toString(16).slice(2)}.tmp`
  );
  try {
    await fs.writeFile(temporaryPath, ciphertext, { flag: "wx", mode: 0o600 });
    // Rename directly so a failed replacement cannot delete the old ciphertext.
    if (openDocument(vscode.Uri.file(encryptedPath))?.isDirty) {
      throw new Error("Encrypted destination has unsaved changes.");
    }
    if (openDocument(target)?.isDirty) throw new Error("Plaintext has unsaved changes.");
    await verifyPlaintext(sourcePath, plaintext, plaintextInfo);
    await fs.rename(temporaryPath, encryptedPath);
    await fs.chmod(encryptedPath, 0o600).catch(() => undefined);
  } finally {
    await fs.unlink(temporaryPath).catch(() => undefined);
  }

  // Always remove the plaintext after the ciphertext has been written.
  // Abort cleanup if the source changed or was replaced while GPG was running.
  if (openDocument(target)?.isDirty) throw new Error("Plaintext has unsaved changes; it was not removed.");
  await securelyDeletePlaintext(sourcePath, plaintext, plaintextInfo);

  const encryptedDocument = await vscode.workspace.openTextDocument(vscode.Uri.file(encryptedPath));
  await vscode.window.showTextDocument(encryptedDocument, { preview: false });
  void vscode.window.showInformationMessage(
    `Encrypted file saved: ${path.basename(encryptedPath)}`
  );
}

async function decryptFile(uri?: vscode.Uri): Promise<void> {
  const target = fileTarget(uri);
  const encryptedPath = target.fsPath;
  if (!encryptedPath.toLowerCase().endsWith(".gpg")) {
    throw new Error("The selected file must end in .gpg.");
  }
  await regularFile(encryptedPath);
  await saveTarget(target);
  const plaintextPath = encryptedPath.slice(0, -4);

  const ciphertext = await fs.readFile(encryptedPath);
  const plaintext = await transformBytes("decrypt", ciphertext);

  // Stage beside the destination and rename into place. On POSIX this
  // atomically replaces an existing plaintext file without a confirmation.
  const temporaryPath = path.join(
    path.dirname(plaintextPath),
    `.${path.basename(plaintextPath)}.${Date.now()}.${Math.random().toString(16).slice(2)}.tmp`
  );
  try {
    await fs.writeFile(temporaryPath, plaintext, { flag: "wx", mode: 0o600 });
    if (openDocument(vscode.Uri.file(plaintextPath))?.isDirty) {
      throw new Error("Plaintext destination has unsaved changes.");
    }
    await fs.rename(temporaryPath, plaintextPath);
    await fs.chmod(plaintextPath, 0o600).catch(() => undefined);
  } finally {
    await fs.unlink(temporaryPath).catch(() => undefined);
  }

  const openDecrypted = vscode.workspace
    .getConfiguration("gpg-vault")
    .get<boolean>("openDecryptedFile", true);
  if (openDecrypted) {
    const decryptedDocument = await vscode.workspace.openTextDocument(vscode.Uri.file(plaintextPath));
    await vscode.window.showTextDocument(decryptedDocument, { preview: false });
  }
  void vscode.window.showInformationMessage(`Decrypted file created: ${path.basename(plaintextPath)}`);
}

async function toggleFileEncryption(): Promise<void> {
  const editor = vscode.window.activeTextEditor;
  if (!editor || editor.document.uri.scheme !== "file") {
    throw new Error("Open a local file before toggling encryption.");
  }

  if (editor.document.uri.fsPath.toLowerCase().endsWith(".gpg")) {
    await decryptFile();
  } else {
    await encryptFile();
  }
}

async function transformSelection(operation: GpgOperation): Promise<void> {
  const editor = vscode.window.activeTextEditor;
  if (!editor) {
    throw new Error("No active editor.");
  }
  const selection = editor.selection;
  if (selection.isEmpty) {
    throw new Error("Select the text to encrypt or decrypt first.");
  }

  const selectedText = editor.document.getText(selection);
  const input = Buffer.from(selectedText, "utf8");
  const output = await transformBytes(operation, input);
  let replacement: string;
  try {
    replacement = new TextDecoder("utf-8", { fatal: true }).decode(output);
  } catch {
    throw new Error("The decrypted data is not valid UTF-8 text and cannot replace an editor selection.");
  }

  await editor.edit((editBuilder) => editBuilder.replace(selection, replacement));
}

export function activate(context: vscode.ExtensionContext): void {
  context.subscriptions.push(
    vscode.workspace.registerTextDocumentContentProvider(VIEW_SCHEME, {
      provideTextDocumentContent: uri => {
        const content = views.get(uri.toString());
        if (content === undefined) throw new Error("View expired; reopen the encrypted file.");
        return content;
      }
    }),
    vscode.commands.registerCommand("gpg-vault.encryptFile", (uri?: vscode.Uri) =>
      showFailure(() => encryptFile(uri))
    ),
    vscode.commands.registerCommand("gpg-vault.decryptFile", (uri?: vscode.Uri) =>
      showFailure(() => decryptFile(uri))
    ),
    vscode.commands.registerCommand("gpg-vault.viewFile", (uri?: vscode.Uri) =>
      showFailure(() => viewFile(uri))
    ),
    vscode.commands.registerCommand("gpg-vault.toggleFileEncryption", () =>
      showFailure(toggleFileEncryption)
    ),
    vscode.commands.registerCommand("gpg-vault.encryptSelection", () =>
      showFailure(() => transformSelection("encrypt"))
    ),
    vscode.commands.registerCommand("gpg-vault.decryptSelection", () =>
      showFailure(() => transformSelection("decrypt"))
    )
  );
}

export function deactivate(): void {
  views.clear();
}

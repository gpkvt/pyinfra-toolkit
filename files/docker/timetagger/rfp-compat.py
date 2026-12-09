"""Apply the opt-in TimeTagger UI compatibility patch before asset compilation."""

import importlib.util
import os
from pathlib import Path
import sys


# Exact source anchors: fail closed on incompatible upstream changes.
RESIZE_OLD = '''        entry = entries.find(lambda entry: entry.target is self.node)
        if entry.devicePixelContentBoxSize:
            # Best if we have the physical pixels ...
            psize = [
                entry.devicePixelContentBoxSize[0].inlineSize,
                entry.devicePixelContentBoxSize[0].blockSize,
            ]
        else:
            # ... but not all browsers support that (see issue #423) ...
            if entry.contentBoxSize:
                lsize = [
                    entry.contentBoxSize[0].inlineSize,
                    entry.contentBoxSize[0].blockSize,
                ]
            else:  # even more backward compat
                lsize = [entry.contentRect.width, entry.contentRect.height]
            ratio = get_pixel_ratio()
            psize = Math.floor(lsize[0] * ratio), Math.floor(lsize[1] * ratio)'''
RESIZE_NEW = '''        # pyinfra-rfp: keep drawing and hit testing in the same CSS space.
        entry = entries.find(lambda entry: entry.target is self.node)
        if not entry:
            return
        lsize = [entry.contentRect.width, entry.contentRect.height]
        ratio = get_pixel_ratio()
        psize = Math.floor(lsize[0] * ratio), Math.floor(lsize[1] * ratio)'''
LOGIN_OLD = 'async function login(payload, silent) {'
LOGIN_NEW = '''async function login(payload, silent) {
    try {
        await login_request(payload, silent);
    } catch (error) {
        console.warn("TimeTagger login failed in browser: " + error.name);
        if (!silent) {
            document.getElementById("result").innerText =
                "Login failed in the browser. Check storage permissions and the console.";
        }
    }
}

async function login_request(payload, silent) {'''
FORM_OLD = '''    let input_p = document.getElementById("input_p");

    but1.onclick = login_credentials;
    but2.onclick = login_localhost;
    input_p.onkeydown = function (e) { if (e.key == "Enter" || e.key == "Return") {login_credentials();} };'''
FORM_NEW = '''    // pyinfra-rfp: one native form submit for mouse and keyboard.
    but1.form.addEventListener("submit", function (e) {
        e.preventDefault();
        login_credentials();
    });
    but2.onclick = login_localhost;'''
PATCHES = {
    "app/utils.py": ((RESIZE_OLD, RESIZE_NEW),),
    "pages/login.md": (
        (LOGIN_OLD, LOGIN_NEW),
        ("    await tools.sleepms(100);", "    // pyinfra-rfp: no artificial login delay."),
        (FORM_OLD, FORM_NEW),
        ("window.addEventListener('load', load);",
         "document.addEventListener('DOMContentLoaded', load, {once: true});"),
    ),
}


def patch_source(source, replacements, name):
    """Accept only one original or already-patched anchor per edit."""
    for old, new in replacements:
        if source.count(new) == 1 and old not in source.replace(new, "", 1):
            continue
        if new in source or source.count(old) != 1:
            raise ValueError(f"TimeTagger RFP patch incompatible with {name}")
        source = source.replace(old, new, 1)
    return source


def patch_package(root):
    """Preflight every edit before writing anything in the container layer."""
    changes = {}
    for name, replacements in PATCHES.items():
        path = root / name
        original = path.read_text(encoding="utf-8")
        updated = patch_source(original, replacements, name)
        if name.endswith(".py"):
            compile(updated, str(path), "exec")
        if original != updated:
            changes[path] = updated
    for path, updated in changes.items():
        path.write_text(updated, encoding="utf-8")
    return len(changes)


def main():
    """Patch the official image's source, then execute its normal entry point."""
    spec = importlib.util.find_spec("timetagger")
    if spec is None or spec.origin is None:
        raise RuntimeError("Cannot locate TimeTagger package for RFP compatibility")
    changed = patch_package(Path(spec.origin).parent)
    print(f"TimeTagger RFP compatibility active ({changed} source files updated)", flush=True)
    os.execv(sys.executable, [sys.executable, "-m", "timetagger", *sys.argv[1:]])


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Apply exact-match FinTS fixes and privacy-preserving response diagnostics."""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

OLD = """                if ($this->action->getTanRequest() != null && !$this->fin_ts->checkDecoupledSubmission($this->action)) {
                    $this->action = ($this->create_action_lambda)();
                }"""
NEW = """                if ($this->action->getTanRequest() != null) {
                    $this->fin_ts->checkDecoupledSubmission($this->action);
                }"""
TARGET = "/app/TanHandler.php"

MACRO_OLD = r"""        window.onload = function() {
            setTimeout(function() {
                document.forms["next-form"].submit();
            }, 2000);
        }
"""

MACRO_NEW = r"""        window.addEventListener("DOMContentLoaded", function () {
            const form = document.forms["next-form"];
            if (!form) return;
            let submitted = false;
            let timer;
            form.addEventListener("submit", function (event) {
                if (submitted) {
                    event.preventDefault();
                    return;
                }
                submitted = true;
                clearTimeout(timer);
                form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach(
                    button => { button.disabled = true; }
                );
            });
            timer = setTimeout(function () {
                if (!submitted) form.requestSubmit();
            }, 2000);
        });
"""

GUARD_OLD = r"""    $fin_ts = FinTsFactory::create_from_session($session);

    $accounts = unserialize($session->get('accounts'));"""

GUARD_NEW = r"""    // A completed statement request must not execute again on a closed dialog.
    if ($session->get('pyinfra_statement_complete', false)) {
        echo $twig->render('error.twig', array(
            'error_header' => 'Statement already retrieved',
            'error_message' => 'This request was already completed. Use the original transaction review page or start a fresh import.'
        ));
        return Step::DONE;
    }

    $fin_ts = FinTsFactory::create_from_session($session);

    $accounts = unserialize($session->get('accounts'));"""

DONE_OLD = r"""            $session->set('import_messages', serialize(array()));

            $fin_ts->close();"""

DONE_NEW = r"""            $session->set('import_messages', serialize(array()));
            $session->set('pyinfra_statement_complete', true);

            $fin_ts->close();"""

MT_OLD = r"""            $this->rawMT940 .= $hikaz->getGebuchteUmsaetze()->getData();
            if ($this->includeUnbooked and $hikaz->getNichtGebuchteUmsaetze() !== null) {"""

MT_NEW = r"""            $this->rawMT940 .= $hikaz->getGebuchteUmsaetze()->getData();
            $pending = $hikaz->getNichtGebuchteUmsaetze();
            error_log('[pyinfra-fints] MT940 pending payload: ' .
                ($pending === null ? 'absent' : (strlen($pending->getData()) > 0 ? 'present' : 'empty')));
            if ($this->includeUnbooked and $hikaz->getNichtGebuchteUmsaetze() !== null) {"""

CAMT_OLD = r"""        // It seems that paginated responses, always contain a whole XML Document
        foreach ($responseHicaz[0]->getGebuchteUmsaetze() as $xml_string) {"""

CAMT_NEW = r"""        $pending = $responseHicaz[0]->nichtGebuchteUmsaetze;
        error_log('[pyinfra-fints] CAMT pending payload: ' .
            ($pending === null ? 'absent' : (strlen($pending->getData()) > 0 ? 'present' : 'empty')));
        // It seems that paginated responses, always contain a whole XML Document
        foreach ($responseHicaz[0]->getGebuchteUmsaetze() as $xml_string) {"""

PATCHES = {
    TARGET: ((OLD, NEW),),
    "/app/public/html/macros.twig": ((MACRO_OLD, MACRO_NEW),),
    "/app/GetImportData.php": ((GUARD_OLD, GUARD_NEW), (DONE_OLD, DONE_NEW)),
    "/vendor/nemiah/php-fints/lib/Fhp/Action/GetStatementOfAccount.php": ((MT_OLD, MT_NEW),),
    "/vendor/nemiah/php-fints/lib/Fhp/Action/GetStatementOfAccountXML.php": ((CAMT_OLD, CAMT_NEW),),
}


def replacement(source):
    """Return patched text only for the exact, unique vulnerable block."""
    if source.count(OLD) == 1 and NEW not in source:
        return source.replace(OLD, NEW, 1)
    return source


def patch_source(source, patches):
    """Apply a file's patch group atomically or report incompatible source."""
    result = source
    for old, new in patches:
        # Some replacements include the original anchor.
        if result.count(new) == 1 and result.replace(new, "", 1).count(old) == 0:
            continue
        if result.count(old) != 1 or new in result:
            return source, "unsupported"
        result = result.replace(old, new, 1)
    return result, "needed" if result != source else "already patched"


def main():
    """Inspect or patch the container without starting or unpausing it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("container")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    changes = []
    unsupported = False
    with tempfile.TemporaryDirectory() as directory:
        for index, (target, patches) in enumerate(PATCHES.items()):
            path = Path(directory) / str(index)
            remote = f"{args.container}:{target}"
            subprocess.run(["docker", "cp", remote, str(path)], check=True,
                           stdout=subprocess.DEVNULL)
            source = path.read_text(encoding="utf-8")
            patched, status = patch_source(source, patches)
            if status == "unsupported":
                unsupported = True
                print(f"Unsupported FinTS source: {target}", file=sys.stderr)
            elif status == "needed":
                changes.append((path, remote, patched))
        if unsupported:
            print("unsupported")
            if args.apply:
                raise SystemExit(1)
            return
        if not changes:
            print("already patched")
            return
        if not args.apply:
            print("needed")
            return
        for path, remote, patched in changes:
            path.write_text(patched, encoding="utf-8")
            subprocess.run(["docker", "cp", str(path), remote], check=True,
                           stdout=subprocess.DEVNULL)
        print("patched")


if __name__ == "__main__":
    main()

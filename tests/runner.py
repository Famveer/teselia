"""Corre los tests y los muestra en una tabla (make test, make test-e2e): una fila por test (✔ correcto · ✘ error ·
↷ omitido), el detalle de los fallos y el total. Termina con código 1 si algo falló.

Uso: python3 -m tests.runner [--quiet] <módulo>...   (--quiet oculta la salida de los tests: prints, logs, avisos)
"""
import contextlib
import io
import sys
import time
import traceback
import unittest

from teselia.i18n import _, lang, use
from teselia.table import BOLD, DIM, FAIL, ICON_COLOR, OK, RED, RESET, SKIP, cut, print_table

LABELS = {"ok": (OK, "correcto"), "skip": (SKIP, "omitido"), "fail": (FAIL, "error"), "error": (FAIL, "error")}
# Las pruebas fijan su idioma (español, el de sus textos esperados); la tabla sale en el del sistema
MESSAGE_LINES = 12   # últimas líneas del traceback (la causa suele estar al final)


class TableResult(unittest.TestResult):

    def __init__(self):
        super().__init__()
        self.rows, self.started = [], {}

    def startTest(self, test):
        super().startTest(test)
        self.started[test.id()] = time.monotonic()

    def _add(self, test, status, message=""):
        test_id = test.id()
        if test_id.startswith(("setUpClass", "setUpModule", "tearDownClass", "tearDownModule")):
            hook, _sep, where = test_id.partition(" ")   # "setUpClass (tests.test_e2e_rag.RagTest)"
            module, name = where.strip("()").split(".")[1], hook
        else:
            module, name = test_id.split(".")[1], test_id.split(".")[-1]
        if status == "skip" and message == "base":
            return   # la clase base de los e2e (tests.e2e), que cada módulo importa
        started = self.started.pop(test_id, None)
        self.rows.append({"module": module, "test": name, "description": test.shortDescription() or "",
                          "status": status, "seconds": time.monotonic() - started if started else 0.0,
                          "message": message})

    @staticmethod
    def _error(err) -> str:
        return "\n".join("".join(traceback.format_exception(*err)).rstrip().splitlines()[-MESSAGE_LINES:])

    def addSuccess(self, test):
        super().addSuccess(test)
        self._add(test, "ok")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._add(test, "fail", self._error(err))

    def addError(self, test, err):
        super().addError(test, err)
        self._add(test, "error", self._error(err))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._add(test, "skip", reason)

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self._add(subtest, "fail" if issubclass(err[0], test.failureException) else "error", self._error(err))


def duration(seconds: float) -> str:
    return f"{seconds:.1f} s" if seconds < 60 else f"{int(seconds // 60)} min {int(seconds % 60)} s"


def main(argv) -> int:
    code = lang()
    quiet = "--quiet" in argv
    modules = [a for a in argv if a != "--quiet"]
    result = TableResult()
    output = io.StringIO()
    with (contextlib.redirect_stdout(output) if quiet else contextlib.nullcontext()), \
            (contextlib.redirect_stderr(output) if quiet else contextlib.nullcontext()):
        unittest.defaultTestLoader.loadTestsFromNames(modules).run(result)
    use(code)

    rows, colors, previous = [], [], None
    for i, r in enumerate(result.rows, 1):
        if previous and r["module"] != previous:
            rows.append(None)
        previous = r["module"]
        icon, label = LABELS[r["status"]]
        rows.append([str(i), r["module"], r["test"], cut(r["description"], 60), f"{icon} {_(label)}",
                     duration(r["seconds"])])
        colors.append({4: ICON_COLOR[icon], **({2: RED} if icon == FAIL else {})})
    print()
    print_table(["#", _("MÓDULO"), "TEST", _("DESCRIPCIÓN"), _("RESULTADO"), _("TIEMPO")], rows, colors)

    bad = [r for r in result.rows if r["status"] in ("fail", "error")]
    if bad:
        print("\n" + BOLD + RED + _("Fallos") + RESET)
    for r in bad:
        print(f"\n{RED}{FAIL} {r['module']} · {r['test']}{RESET}")
        for text in r["message"].splitlines():
            print(f"  {DIM}{text}{RESET}")
    ok = sum(r["status"] == "ok" for r in result.rows)
    skip = sum(r["status"] == "skip" for r in result.rows)
    total = sum(r["seconds"] for r in result.rows)
    passed, failed, skipped = _("{n} correctos", n=ok), _("{n} con error", n=len(bad)), _("{n} omitidos", n=skip)
    print(f"\n{ICON_COLOR[OK]}{OK} {passed}{RESET}   " + (f"{RED}{FAIL} {failed}{RESET}" if bad else f"{FAIL} {failed}")
          + (f"   {ICON_COLOR[SKIP]}{SKIP} {skipped}{RESET}" if skip else "")
          + f"   ({len(result.rows)} tests · {duration(total)})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

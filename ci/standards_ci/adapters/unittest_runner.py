"""Runs a repository's unittest tests and writes what became of each as JSON. Started by the unittest
adapter with the repository as its working directory; `argv` is the report, the folder of the tests, then the tests to run."""

import json
import sys
import time
import unittest


class Result(unittest.TextTestResult):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.found = {}

    def startTest(self, test):
        self.found[test.id()] = {"id": test.id(), "verdict": "passed", "detail": "", "at": time.monotonic(), "seconds": 0}
        super().startTest(test)

    def stopTest(self, test):
        r = self.found[test.id()]
        r["seconds"] = round(time.monotonic() - r["at"], 4)
        super().stopTest(test)

    def note(self, test, verdict, detail):
        r = self.found.setdefault(test.id(), {"id": test.id(), "verdict": verdict, "detail": "", "at": 0, "seconds": 0})
        r["verdict"], r["detail"] = verdict, (r["detail"] + "\n" + detail).strip()

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.note(test, "failed", self.failures[-1][1])

    def addError(self, test, err):
        super().addError(test, err)
        self.note(test, "failed", self.errors[-1][1])

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.note(test, "failed", f"{subtest.id()}\n" + self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.note(test, "skipped", reason)

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.note(test, "failed", "it was expected to fail, and passed")


def main():
    report, home, names = sys.argv[1], sys.argv[2], sys.argv[3:]
    sys.path.insert(0, ".")
    loader = unittest.TestLoader()
    # Found from their folder as its own top, the way `python3 -m unittest discover -s tests` does.
    if names:
        sys.path.insert(0, home)
    suite = loader.loadTestsFromNames(names) if names else loader.discover(home)
    result = unittest.TextTestRunner(resultclass=Result, verbosity=2).run(suite)
    with open(report, "w") as f:
        json.dump([{k: v for k, v in r.items() if k != "at"} for r in result.found.values()], f)


main()

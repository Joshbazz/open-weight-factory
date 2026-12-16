"""Made-up stand-ins for everything outside the application, small enough to read in one go. A test scripts what
the pod sends back, what the suite and CI say and what the judge says, then reads what the stage did with it."""
from dataclasses import replace

from openfactory.domain.records import Change, Machine, Quote, SessionResult, SuiteRun, TestList, Tidying


class Pod:
    """A build session sends back `built`. Every other session sends back the next thing the test scripted: a diff
    ("" = it changed nothing), or a whole SessionResult when the test cares how the session ended."""

    def __init__(self, built="", then=()):
        self.built, self.then, self.asked = built, list(then), []

    def run(self, requests):
        self.asked += requests
        return {r.id: self.answer(r) for r in requests}

    def answer(self, request):
        sent = self.built if request.role == "build" else self.then.pop(0)
        if isinstance(sent, SessionResult):
            return sent
        return SessionResult(request.id, 0, "completed", 60, sent, report="STATUS: done")


class Repo:
    def read_at_base(self, ticket, path):
        return None

    def read(self, path):
        return None

    def is_file(self, path):
        return False

    def find(self, pattern):
        return []

    def join(self, ticket, diffs):
        return Change(1, "".join(diffs[p] for p in sorted(diffs))), {p: "applied" for p in diffs}

    def replace(self, ticket, diff, revision):
        return Change(revision, diff)

    def tidy(self, ticket, change, planned):
        return change, Tidying()


class Tests:
    """The suite is green unless the test says which tests a given diff leaves failing. CI answers by which change
    it is shown. `lists` gives the tests a check's suite run had, by the junit name on that check."""

    def __init__(self, ci=None, red=None, lists=None):
        self.ci_says, self.ci_asked, self.red, self.lists, self.suites = ci or {}, [], red or {}, lists or {}, []

    def suite(self, ticket, change):
        self.suites.append(change.diff)
        return SuiteRun(10, tuple(self.red.get(change.diff, ())), junit=change.diff)

    def own_check(self, ticket, change):
        return None

    def test_list(self, check):
        return self.lists.get(check.junit, TestList())

    def ci(self, ticket, change):
        self.ci_asked.append(change.diff)
        return self.ci_says[change.diff]


class Judge:
    def __init__(self, *verdicts):
        self.verdicts, self.asked = list(verdicts), []

    def judge(self, case):
        self.asked.append(case.change)
        return self.verdicts.pop(0)


class Store:
    """Remembers every save, in order."""

    def __init__(self):
        self.saved = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.saved.append((name, args, kwargs))


class Rental:
    """A provider a test scripts: its price, whether it has stock, and what each read of a machine shows.
    `shows` is the states a rented machine goes through, one per read; the last one repeats."""

    name = "made-up-cloud"

    def __init__(self, usd_per_hour=2.69, available=True, already=(), shows=("starting", "running"), stops=True):
        self.usd_per_hour, self.available, self.stops = usd_per_hour, available, stops
        self.fleet = {machine.id: machine for machine in already}
        self.shows, self.did = list(shows), []

    def quote(self, spec):
        self.did.append("quote")
        return Quote(self.name, spec, self.usd_per_hour, self.available, note="US-EAST")

    def stop_from_inside(self, machine_id):
        return f"made-up-cloud stop {machine_id}"

    def machines(self):
        self.did.append("machines")
        return list(self.fleet.values())

    def rent(self, spec, name):
        self.did.append(f"rent {name}")
        self.fleet["m-1"] = Machine("m-1", self.name, "starting", name=name, usd_per_hour=self.usd_per_hour)
        return self.fleet["m-1"]

    def machine(self, machine_id):
        self.did.append(f"read {machine_id}")
        machine = self.fleet[machine_id]
        if machine.state != "stopped" and self.shows:
            state = self.shows.pop(0) if len(self.shows) > 1 else self.shows[0]
            reachable = state == "running"
            machine = replace(machine, state=state, ip="10.0.0.1" if reachable else "", port=22 if reachable else 0)
            self.fleet[machine_id] = machine
        return machine

    def stop(self, machine_id):
        self.did.append(f"stop {machine_id}")
        if self.stops:
            self.fleet[machine_id] = replace(self.fleet[machine_id], state="stopped", ip="", port=0)

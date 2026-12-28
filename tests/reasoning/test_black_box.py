# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Independent reasoning checks. Run with python -m tests.reasoning.test_black_box."""

from collections import Counter
from dataclasses import replace
from fractions import Fraction as Q
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic

import pytest

from deeptutor.services.reasoning_labs.calculators.rates import two_leg_rates
from deeptutor.services.reasoning_labs.contracts import PackError
from deeptutor.services.reasoning_labs.engine import evaluate
from deeptutor.services.reasoning_labs.pack import check_pack
from deeptutor.services.reasoning_labs.projection import project

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "packs/examples"
TRIP, GRID, LOGIC = "ride.home", "books.blue", "logic.badge"
CHANGES = {
    TRIP: "home",
    GRID: "grow_blue",
    LOGIC: "stay_out",
    "bayes.screening": "lower_prevalence",
    "berkson.filter": "admit_either",
    "braess.shortcut": "open_shortcut",
    "ergodic.gamble": "add_volatility",
    "float.cancel": "increase_big",
    "hash.birthday": "add_keys",
    "highdim.shell": "raise_dimension",
    "law.overdetermination": "add_cause_b",
    "series.rearrangement": "rearrange",
    "simpson.clinic": "shift_case_mix",
}
ENDPOINT = "/api/reasoning-labs/preview"


def sample(name):
    return json.loads((EXAMPLES / f"{name}.json").read_bytes())


def run_case(name):
    # Read the public input only. The expected values below do not use its expect block.
    return check_pack((EXAMPLES / f"{name}.json").read_bytes())


def rate_table():
    rows = []
    speeds = (10, 15, 20, 30)
    for a, b, t in product(speeds, speeds, (Q(1, 2), Q(1), Q(2), Q(3))):
        distance = a + b * t
        reference = distance / (1 + t)
        mean, original_clock = Q(a + b, 2), distance / 2
        actual = two_leg_rates(a, b, 1, t)
        assert (actual.total_rate, actual.simple_mean, actual.fixed_time) == (
            reference,
            mean,
            original_clock,
        )
        # Inject the wrong rate into the distance invariant, independently of the engine.
        rejected = mean * (1 + t) != distance
        distinct = len({mean, original_clock, reference})
        if distinct == 2:
            assert reference == mean
        rows.append(
            dict(
                a=a,
                b=b,
                t=str(t),
                R=str(reference),
                H1=str(mean),
                H2=str(original_clock),
                distinct=distinct,
                mutant_rejected=rejected,
            )
        )
    assert Counter(r["distinct"] for r in rows) == {1: 16, 2: 12, 3: 36}
    assert sum(r["mutant_rejected"] for r in rows) == 36
    return rows


def worlds():
    # Persistent physical book identities. Change only the covers of books 12..41.
    star = set(range(10))
    blue = set(range(8)) | {10, 11}
    grids = []
    for cover in (blue, blue | set(range(12, 42))):
        cells = [(n in star, n in cover) for n in range(100)]
        counts = [cells.count(state) for state in ((1, 1), (0, 1), (1, 0), (0, 0))]
        grids.append(
            dict(
                cells=cells,
                counts=counts,
                candidate=str(Q(counts[0], len(star))),
                reference=str(Q(counts[0], len(cover))),
            )
        )
    truth = [
        dict(badge=b, entered=e, necessary=not e or b, converse=not b or e, iff=b == e)
        for b, e in product((False, True), repeat=2)
    ]
    return grids, truth


def expectations():
    (pre, post), truth = worlds()
    return {
        TRIP: (["20", "20"], ["20", str(Q(60, 1 + 3))]),
        GRID: ([pre["candidate"], pre["reference"]], [post["candidate"], post["reference"]]),
        LOGIC: tuple([truth[i]["converse"], truth[i]["necessary"]] for i in (3, 2)),
        "bayes.screening": (["9/10", "9/10"], ["9/10", "1/12"]),
        "simpson.clinic": (["6/5", "6/5"], ["18/37", "6/5"]),
        "berkson.filter": (["1/5", "1/5"], ["1/5", "5/6"]),
        "ergodic.gamble": (["441/400", "441/400"], ["441/400", "9/10"]),
        "highdim.shell": (["1/5", "1/5"], ["1/5", "8717049/9765625"]),
        "series.rearrangement": (["533/840", "533/840"], ["533/840", "353201/360360"]),
        "hash.birthday": (["1/32", "1/32"], ["3/16", "33976219/67108864"]),
        "float.cancel": (["1", "1"], ["0", "1"]),
        "braess.shortcut": (["65", "65"], ["65", "80"]),
        "law.overdetermination": ([True, True], [False, True]),
    }


def question_only(artifact):
    assert artifact["state"] == "await_prediction"
    assert artifact["schema"] == "lab-artifact.v1" and artifact["mode"] == "teaching"
    assert set(artifact["allowed"]) == {"predict", "reveal", "dismiss"}
    assert set(artifact) == set(
        "schema request_id run_id rev mode state origin profile binding_ref rule_ref "
        "view change prompt response allowed".split()
    )
    assert set(artifact["view"]) == set(
        {
            "trip": "kind outKmh backKmh outHours",
            "grid": "kind total starred both blueBefore blueAfter",
            "logic": "kind event required entered badge",
            "bayes": "kind population sensitivity specificity prevalence",
            "collider": "kind both aOnly bOnly neither",
            "braess": "kind commuters ratePerMin fixedMinutes",
            "ergodicity": "kind gainPct lossPct betPct",
            "precision": "kind bigBefore bigAfter small precisionDigits",
            "birthday": "kind buckets itemsAfter",
            "shell": "kind innerNum innerDen dimAfter",
            "causation": "kind actorA actorB outcome",
            "series": "kind groups posPerNeg",
            "simpson": "kind patientsPerClinic mildA severeA mildB severeB severeShareA",
        }[artifact["view"]["kind"]].split()
    )
    assert set(artifact["response"]) <= {"kind", "unit"}
    assert set(artifact["origin"]) == {"kind", "id", "rev"}
    serialized = json.dumps(artifact, ensure_ascii=False).lower()
    if artifact["view"]["kind"] in ("trip", "grid", "logic"):
        assert "expect" not in serialized
    for leak in (
        '"expect"',
        '"labels"',
        '"explanation"',
        '"traces"',
        '"rule_labels"',
        "comparison",
        "answer",
        "oracle",
        "derived",
        "first_diff",
        "verdict",
        "correct",
        "trajectory",
        "判定",
        "正确答案",
        "15 km",
        "1/5",
    ):
        assert leak not in serialized


def snapshots():
    result = {}
    for name, pairs in expectations().items():
        run = run_case(name)
        before, after = pairs
        assert (list(run.before), list(run.after)) == (before, after)
        for lang in ("en", "zh-CN"):
            frames = {}
            for i, phase in enumerate(("prepare", "reveal"), 1):
                frames[phase] = project(
                    run.case,
                    run,
                    phase=phase,
                    request_id=f"q{i}",
                    run_id="r1",
                    rev=i,
                    locale=lang,
                    binding_ref="b1",
                    rule_ref=None,
                )
            question_only(frames["prepare"])
            comparison = frames["reveal"]["comparison"]
            assert comparison["before"] == before and comparison["after"] == after
            result[f"{name}/{lang}"] = frames
    assert set(result) == {f"{name}/{lang}" for name in CHANGES for lang in ("en", "zh-CN")}
    return result


def test_rate_matrix_and_mutant():
    rate_table()
    same = two_leg_rates(15, 15, 1, 3)
    assert same.simple_mean == same.total_rate == 15
    assert same.fixed_time == 30


@pytest.mark.parametrize("hours", [1, 2])
def test_ride_clocks(hours):
    case = replace(run_case(TRIP).case, facts=dict(outKmh=30, backKmh=10, outHours=hours))
    normal = evaluate(case, "home", None)
    assert normal.before == ("20", "20") and normal.after == ("20", "15")
    assert normal.derived["hours"] == [str(hours), str(3 * hours)]
    assert normal.derived["total_h"] == str(4 * hours)
    assert normal.derived["total_km"] == str(60 * hours)
    assert evaluate(case, "home", "fixed_time").after == (str(Q(60 * hours, 2 * hours)), "15")
    assert evaluate(case, "home", "total_rate").after == ("15", "15")
    assert evaluate(case, "equal_time", None).after == ("20", "20")


def test_grid_and_truth():
    (pre, post), table = worlds()
    assert sum(a != b for a, b in zip(pre["cells"], post["cells"], strict=True)) == 30
    grid = run_case(GRID)
    assert grid.derived["cells_before"] == pre["counts"] == [8, 2, 2, 88]
    assert grid.derived["cells_after"] == post["counts"] == [8, 32, 2, 58]
    assert (grid.derived["numerator"], grid.derived["denominator"]) == (8, 40)
    reverse = evaluate(grid.case, "swap_given", None)
    assert (reverse.derived["numerator"], reverse.derived["denominator"]) == (8, 10)
    assert reverse.after == ("1/5", "4/5")
    logic = run_case(LOGIC)
    assert json.dumps(logic.derived["rows"], sort_keys=True) == json.dumps(table, sort_keys=True)
    assert evaluate(logic.case, "enter_without_badge", None).after == (True, False)


def test_prepare_reveal_projection():
    snapshots()


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        (TRIP, {"backKmh": 30}),
        (TRIP, {"backKmh": 0}),
        (TRIP, {"backKmh": "10 mph"}),
        (TRIP, {"outHours": -1}),
        (TRIP, {"unit": "minutes"}),
        (GRID, {"starred": 0}),
        (GRID, {"both": 11}),
        (GRID, {"blueAfter": 99}),
        (GRID, {"total": 101}),
        (LOGIC, {"event": "wore a badge"}),
    ],
)
def test_out_of_domain(name, bad):
    case = run_case(name).case
    with pytest.raises(PackError):
        evaluate(replace(case, facts={**case.facts, **bad}), CHANGES[name], None)


def cli(home, *args, code=0):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "DEEPTUTOR_HOME": str(home),
        "PYTHONDONTWRITEBYTECODE": "1",
        "LC_ALL": "C",
    }
    proc = subprocess.run(
        [sys.executable, "-B", "-S", "-m", "deeptutor.packs", "check", *args, "--json"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == code, (proc.stdout, proc.stderr)
    assert not home.exists(), "offline check wrote into a study home"
    return json.loads(proc.stdout)


def test_green_red_green(tmp_path):
    home = tmp_path / "unused"
    good = cli(home)
    assert good["passed"] == len(good["results"]) == 13 and {
        r["id"] for r in good["results"]
    } == set(CHANGES)
    path = tmp_path / f"{TRIP}.json"
    pack = sample(TRIP)
    path.write_text(json.dumps(pack))
    assert cli(home, path)["passed"] == 1
    times = []
    for _ in range(5):
        start = monotonic()
        pack["expect"]["after"][1] = "20"
        path.write_text(json.dumps(pack))
        report = cli(home, path, code=1)
        failure = report["results"][0]
        assert failure["code"] == "E_EXPECT" and failure["pointer"] == "/expect/after/1"
        assert failure["computed"] == "15" and failure["declared"] == "20"
        pack["expect"]["after"][1] = "15"
        path.write_text(json.dumps(pack))
        assert cli(home, path)["passed"] == 1
        times.append(monotonic() - start)
    assert max(times) <= 10
    pack["facts"]["backKmh"] = 15
    path.write_text(json.dumps(pack))
    cli(home, path, code=1)
    equal, home_rate = str(Q(30 + 15, 2)), str(Q(60, 1 + 2))
    pack["expect"] = dict(before=[equal, equal], after=[equal, home_rate])
    path.write_text(json.dumps(pack))
    assert cli(home, path)["results"][0]["after"] == ["45/2", "20"]


@pytest.mark.parametrize(
    ("name", "key", "value"),
    [
        (TRIP, "schema", 2),
        (TRIP, "rev", True),
        (TRIP, "profile", "rate.pool"),
        (TRIP, "facts.backKmh", 0),
        (TRIP, "facts.outHours", 1.0),
        (TRIP, "facts.distance", 40),
        (TRIP, "facts.backKmh", 30),
        (TRIP, "expect.after", ["20", "30/2"]),
        (TRIP, "expect.after", ["20", "1/0"]),
        (TRIP, "answer", 15),
        (TRIP, "source.line", "<script>15</script>"),
        (GRID, "facts.starred", 0),
        (GRID, "facts.blueAfter", 100),
        (GRID, "facts.both", 11),
        (LOGIC, "expect.after", [0, 1]),
        (LOGIC, "facts.event", "wore a badge"),
        (LOGIC, "split", "private"),
    ],
)
def test_cli_rejects_bad_packs(tmp_path, name, key, value):
    path = tmp_path / f"{name}.json"
    pack = sample(name)
    *parents, last = key.split(".")
    obj = pack
    for parent in parents:
        obj = obj[parent]
    obj[last] = value
    data = json.dumps(pack).encode()
    path.write_bytes(data)
    report = cli(tmp_path / "unused", path, code=1)
    assert report["passed"] == 0 and not report["results"][0]["ok"]
    assert path.read_bytes() == data


def test_missing_incomplete_and_duplicate(tmp_path):
    home, file = tmp_path / "unused", tmp_path / f"{TRIP}.json"
    cli(home, file, code=2)
    cli(home, tmp_path, code=2)
    raw = json.dumps(sample(TRIP))
    for malformed in ('{"rev":1,' + raw[1:], raw.replace('"schema": 1,', "")):
        file.write_text(malformed)
        cli(home, file, code=1)
    (tmp_path / "broken.json").symlink_to(tmp_path / "absent.json")
    cli(home, tmp_path, code=2)


def test_offline_stdlib_no_argument(tmp_path):
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "DEEPTUTOR_HOME": str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "-B", "-S", "-m", "deeptutor.packs", "check"],
        env=env,
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0 and "13/13 PASS" in result.stdout
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("defect", ["encoding", "deep", "oversize", "remote", "duplicate", "leak"])
def test_cli_malformed_bytes(tmp_path, defect):
    path = tmp_path / "ride.home.json"
    data = sample(TRIP)
    raw = json.dumps(data).encode()
    raw = {
        "encoding": b"\xff" + raw,
        "deep": b"[" * 14 + raw + b"]" * 14,
        "oversize": raw.ljust(65537),
        "remote": json.dumps({**data, "$ref": "https://unavailable.invalid/"}).encode(),
        "duplicate": b'{"id":"ride.home",' + raw[1:],
        "leak": json.dumps({**data, "comparison": {"after": ["20", "15"]}}).encode(),
    }[defect]
    path.write_bytes(raw)
    report = cli(tmp_path / "unused", path, code=1)
    assert not report["passed"]


def test_http_contract_when_mounted(local_admin_token, request):
    # The standalone pack checker has no router. Once either registration or module exists, a missing
    # mount is an error, never a reason to silently exempt a merged candidate.
    api = ROOT / "deeptutor/api"
    if not (api / "routers/reasoning_labs.py").exists():
        assert "reasoning_labs" not in (api / "main.py").read_text()
        assert ENDPOINT not in (ROOT / "web/contracts/schema/openapi.json").read_text()
        return
    request.getfixturevalue("initialized_agent_settings")
    from fastapi.testclient import TestClient

    from deeptutor.api.main import app

    assert set(app.openapi()["paths"][ENDPOINT]) == {"post"}
    client = TestClient(
        app,
        base_url="http://127.0.0.1:8001",
        client=("127.0.0.1", 51002),
        headers={"Origin": "http://127.0.0.1:8001"},
    )
    for name, pairs in expectations().items():
        req = dict(
            request_id="q1",
            run_id="r1",
            rev=1,
            locale="en",
            op="prepare",
            origin=dict(kind="pack", id=name, rev=1),
            change=CHANGES[name],
            rule=None,
        )
        client.headers.pop("authorization", None)
        assert client.post(ENDPOINT, json=req).status_code in (401, 403)
        client.headers["Authorization"] = f"Bearer {local_admin_token}"
        assert (
            client.post(ENDPOINT, json=req, headers={"Origin": "https://other.invalid"}).status_code
            == 403
        )
        response = client.post(ENDPOINT, json=req)
        assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
        question_only(response.json())
        reveal = dict(
            req, request_id="q2", rev=2, op="reveal", binding_ref=response.json()["binding_ref"]
        )
        assert client.post(ENDPOINT, json={**reveal, "run_id": "r2"}).status_code == 409
        assert client.post(ENDPOINT, json={**req, "correct": True}).status_code == 422
        result = client.post(ENDPOINT, json=reveal)
        assert result.status_code == 200 and "no-store" in result.headers["cache-control"]
        comparison = result.json()["comparison"]
        assert [comparison["before"], comparison["after"]] == list(pairs)
    client.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    print(json.dumps(dict(rates=rate_table(), worlds=worlds(), snapshots=snapshots())))

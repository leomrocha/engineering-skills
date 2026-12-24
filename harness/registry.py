"""Project-local procedure snapshots with compare-and-swap activation."""

import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from .policy import resolve
from .state import digest, encode, require, text

WORKER = Path(__file__).with_name("worker.py").resolve()


def host():
    return dict(
        python=sys.version,
        interpreter=sys.executable,
        worker=digest(WORKER.read_bytes()),
        schema=1,
    )


def relative(name):
    path = Path(text(name))
    require(
        not path.is_absolute()
        and ".." not in path.parts
        and path.as_posix() == name
        and not any(p.startswith(".") for p in path.parts)
        and path.suffix in (".json", ".py"),
        "use a direct relative dependency path",
    )
    return path


def invoke(snapshot, data):
    require(
        snapshot["host"] == host(), "host changed, stage and check this procedure again"
    )
    with tempfile.TemporaryDirectory() as work:
        root = Path(work).resolve()
        for name, blob in snapshot["files"].items():
            path = root / relative(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(base64.b64decode(blob, validate=True))
        request = root / ".request.json"
        request.write_bytes(encode(data))
        # Fail closed when the platform lacks Landlock or libseccomp.
        args = ["/usr/bin/setpriv", "--no-new-privs", "--landlock-access", "fs"]
        for directory in sorted(
            {
                root,
                Path(sys.prefix),
                Path(sys.base_prefix),
                Path("/usr/lib"),
                Path("/usr/lib64"),
            }
        ):
            if directory.is_dir():
                args.extend(
                    [
                        "--landlock-rule",
                        f"path-beneath:execute,read-file,read-dir:{directory}",
                    ]
                )
        for path in (
            Path(sys.executable).resolve(),
            WORKER,
            Path("/dev/urandom"),
            Path("/etc/ld.so.cache"),
        ):
            if path.exists():
                perms = (
                    "execute,read-file"
                    if path == Path(sys.executable).resolve()
                    else "read-file"
                )
                args.extend(["--landlock-rule", f"path-beneath:{perms}:{path}"])
        args.extend(
            [
                sys.executable,
                "-IB",
                str(WORKER),
                snapshot["contract"]["entry"],
                str(request),
            ]
        )
        process = subprocess.run(
            args,
            cwd=root,
            env={"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
            start_new_session=True,
        )
        require(
            not process.returncode,
            "procedure failed: " + process.stderr[-1500:].decode(errors="replace"),
        )
        output = json.loads(process.stdout)
        require(isinstance(output, dict), "expected an object from the procedure")
        reader = snapshot["contract"].get("cad_reader")
        if reader:
            require(
                set(output) == set(reader["output"]["envelope"])
                and output.get("operation") == reader["operation"]
                and output.get("request_sha256") == digest(data),
                "CAD reader returned a different operation or request",
            )
        if "request_sha256" in output:
            require(
                output["request_sha256"] == digest(data),
                "procedure read a different input",
            )
        return output


def field(record, path):
    for key in text(path).split("."):
        record = record[key]
    return record


def check_output(contract, output):
    for key in contract["checks"]:
        require(field(output, key) is not None, f"missing result field {key}")
    return contract["checks"]


def stage(store, contract, *, bundle=None):
    from . import components, operations

    require("cad_reader" not in contract or bundle is not None,
            "CAD reader ownership requires the verified stage-cad entry point")
    with store.transaction() as state:
        policy = resolve(store, state)
        require(policy["harness"], "harness off")
    for key in ("entry", "owner", "source", "role", "operation", "term"):
        text(contract[key])
    operations.validate_investigation_contract(contract)

    def require_stage_skills(state):
        operations.route(contract["role"], "local-retrieval", store=store, state=state)
        components.require_reader(store, state, contract["operation"], reviewed=bundle is not None)

    require_stage_skills(state)
    require(
        type(contract["conditions"]) is dict
        and contract["checks"]
        and contract["cases"],
        "supply conditions, checks and regression cases",
    )
    calculation = contract.get("calculation")
    if calculation is not None:
        require(
            type(calculation) is dict
            and calculation.keys() == {
                "access", "deterministic", "inputs", "assumptions", "formula", "result_reference"
            }
            and calculation["access"] == "read-only"
            and calculation["deterministic"] is True
            and type(calculation["inputs"]) is list
            and type(calculation["assumptions"]) in (dict, list)
            and all(type(calculation[key]) is str and calculation[key].strip()
                    for key in ("formula", "result_reference")),
            "calculation reuse requires declared read-only deterministic inputs, assumptions, formula and result reference",
        )
    require(contract["entry"].endswith(".py"), "expected a Python entry point")
    files = {}
    for name in [contract["entry"], *contract.get("dependencies", [])]:
        if bundle is not None:
            # Only the operator's typed compiler supplies a bundle. CLI JSON cannot set it.
            relative(name)
            files[name] = base64.b64encode(bundle[name]).decode()
            continue
        path = store.project / relative(name)
        require(
            path.resolve() == path and path.is_file(),
            f"missing or indirect dependency {name}",
        )
        files[name] = base64.b64encode(path.read_bytes()).decode()
    snapshot = dict(files=files, contract=contract, host=host())
    revision = digest(snapshot)
    receipts = []
    for case in contract["cases"]:
        require_stage_skills(store.snapshot())
        output = invoke(snapshot, case["input"])
        check_output(contract, output)
        require(case["expected"], "missing regression criteria")
        for path, expected in case["expected"].items():
            actual = field(output, path)
            if isinstance(expected, dict) and set(expected) == {
                "minimum",
                "maximum",
                "source",
            }:
                text(expected["source"])
                require(
                    type(actual) in (int, float)
                    and expected["minimum"] <= actual <= expected["maximum"],
                    f"outside fixture interval at {path}",
                )
            else:
                require(
                    encode(actual) == encode(expected), f"unexpected result at {path}"
                )
        receipts.append(
            dict(input_digest=digest(case["input"]), output_digest=digest(output))
        )
    with store.transaction() as state:
        require(policy == resolve(store, state), "policy changed during stage")
        require_stage_skills(state)
        state["stages"][revision] = snapshot
    return dict(
        revision=revision,
        cases=receipts,
        files={k: digest(base64.b64decode(v)) for k, v in files.items()},
        host=snapshot["host"],
    )


def snapshot_for(state, op, revision=None):
    revision = revision or state["active"].get(op)
    require(revision and revision not in state["quarantine"], "no eligible procedure")
    snapshot = state["stages"][revision]
    require(
        digest(snapshot) == revision and snapshot["contract"]["operation"] == op,
        "changed procedure manifest",
    )
    require(snapshot["host"] == host(), "incompatible host")
    return revision, snapshot


def activate(
    store, op, revision, previous, reviewer, rollback=False, to_inactive=False
):
    with store.transaction() as state:
        require(resolve(store, state)["harness"], "harness off")
        require(state["active"].get(op) == previous, "stale activation")
        require(revision != previous, "already active")
        require(
            not to_inactive or (rollback and revision is None),
            "invalid inactive rollback",
        )
        if rollback:
            require(previous, "active procedure required")
            _, current = snapshot_for(state, op, previous)
            require(
                text(reviewer) != current["contract"]["owner"],
                "require an independent reviewer",
            )
            last = next(
                (row for row in reversed(state["history"]) if row["operation"] == op),
                None,
            )
            require(
                last and last["revision"] == previous and not last["rollback"],
                "current revision has no activation predecessor",
            )
            require(
                last["previous"] == revision,
                "rollback must restore the activation predecessor",
            )
        if not to_inactive:
            _, snapshot = snapshot_for(state, op, revision)
            require(
                text(reviewer) != snapshot["contract"]["owner"],
                "require an independent reviewer",
            )
        receipt = dict(
            operation=op,
            revision=revision,
            previous=previous,
            reviewer=reviewer,
            rollback=rollback,
            host=host(),
        )
        if rollback:
            state["quarantine"].append(previous)
        if to_inactive:
            del state["active"][op]
        else:
            state["active"][op] = revision
        state["history"].append(receipt)
        return receipt

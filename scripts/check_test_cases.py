"""Check named cases in one local JUnit XML report read from stdin."""
import argparse
from collections import defaultdict
import sys
import xml.etree.ElementTree as ET


def check(report, expected, *, qualified=False):
    """Optionally match exact (classname, name) pairs within a verified run."""
    if report.tag not in {"testsuite", "testsuites"}:
        print("Expected a JUnit testsuite or testsuites document.", file=sys.stderr)
        return 2

    failed = False
    results = defaultdict(list)
    for node in report.iter():
        if node.tag == "testcase":
            key = node.get("name")
            if qualified:
                key = (node.get("classname"), key)
            results[key].append(node)
        elif node.tag in {"error", "failure"}:
            failed = True
        elif node.tag in {"testsuite", "testsuites"}:
            if any(node.get(field, "0") != "0" for field in ("errors", "failures")):
                failed = True

    incomplete = False
    for name in expected:
        matches = results[name]
        if len(matches) != 1:
            print(f"Expected one result, found {len(matches)}: {name}", file=sys.stderr)
            incomplete = True
            continue
        case = matches[0]
        status = case.get("status", "").lower()
        if (status not in {"", "passed", "pass", "run", "success"}
                or case.get("result", "").lower() not in {"", "passed", "completed", "success"}
                or any(child.tag not in {"system-out", "system-err", "properties"} for child in case)):
            print(f"No unambiguous pass: {name}", file=sys.stderr)
            incomplete = True

    if failed:
        print("The report contains failures or errors.", file=sys.stderr)
        return 1
    if incomplete:
        return 2
    print(f"Verified {len(expected)} required test case(s).")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="+", help="Exact, unique testcase names required in this run")
    args = parser.parse_args()
    if len(set(args.names)) != len(args.names) or not all(name.strip() for name in args.names):
        parser.error("Expected distinct non-empty testcase names.")
    try:
        report = ET.parse(sys.stdin.buffer).getroot()
    except (ET.ParseError, OSError, LookupError, ValueError) as error:
        parser.exit(2, f"Cannot read the JUnit report: {error}\n")
    return check(report, args.names)


if __name__ == "__main__":
    raise SystemExit(main())

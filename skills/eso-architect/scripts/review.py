"""Compare small architecture sketches. JSON on stdin only, no project access."""
import json
import sys


def check(ok, message):
    if not ok:
        raise ValueError(message)


def name(value):
    return isinstance(value, str) and value.strip() == value and bool(value)


def names(values, field):
    check(isinstance(values, list) and all(map(name, values)), field + " must be a list of names")
    check(len(set(values)) == len(values), field + " contains duplicate names")
    return set(values)


def unique(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result, "duplicate key: " + key)
        result[key] = value
    return result


def compare(data):
    check(isinstance(data, dict) and set(data) <= {"required", "items", "plans", "forbidden", "unproven"},
          "use required, items, plans, and optional forbidden, unproven")
    goals = names(data.get("required"), "required")
    check(goals, "give at least one required outcome")
    items, plans = data.get("items"), data.get("plans")
    for table in (items, plans):
        check(isinstance(table, dict) and table and all(map(name, table)), "items and plans must be nonempty objects")

    def refs(raw, field):
        result = names(raw, field)
        unknown = result.difference(items)
        check(not unknown, field + " has unknown items: " + ", ".join(sorted(unknown)))
        return result

    forbidden = refs(data.get("forbidden", []), "forbidden")
    unproven = refs(data.get("unproven", []), "unproven")
    needs, covers = {}, {}
    for item, row in items.items():
        check(isinstance(row, dict) and set(row) <= {"needs", "covers"}, item + " expects needs and/or covers")
        needs[item] = refs(row.get("needs", []), item + ".needs")
        covers[item] = names(row.get("covers", []), item + ".covers")
        check(covers[item] <= goals, item + " claims an outcome outside required")

    reports = {}
    for plan, chosen in plans.items():
        roots = refs(chosen, plan)
        paths, loops = {}, []

        def visit(item, path):
            if item in path:
                loops.append(path[path.index(item):] + [item])
                return
            if item in paths:
                return
            paths[item] = path + [item]
            for dep in sorted(needs[item]):
                visit(dep, paths[item])

        for item in sorted(roots):
            visit(item, [])
        active = set(paths)
        claims = {g: sorted(i for i in active if g in covers[i]) for g in sorted(goals)}
        # An item can support a required outcome indirectly as a dependency.
        useful = {i for i in active if covers[i]}
        pending = list(useful)
        while pending:
            extra = needs[pending.pop()] - useful
            useful.update(extra)
            pending.extend(extra)
        reports[plan] = {
            "modeled_items": len(active),
            "implicit": sorted(active - roots),
            "forbidden_paths": [paths[i] for i in sorted(active & forbidden)],
            "unproven_paths": [paths[i] for i in sorted(active & unproven)],
            "cycles": loops,
            "missing": [g for g, providers in claims.items() if not providers],
            "overlap": {g: providers for g, providers in claims.items() if len(providers) > 1},
            "no_current_outcome": sorted(active - useful),
        }
    return reports


def main():
    try:
        model = json.load(sys.stdin, object_pairs_hook=unique)
        result = compare(model)
    except (ValueError, RecursionError) as exc:
        print("Invalid architecture model: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

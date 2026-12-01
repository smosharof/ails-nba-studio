"""07_deploy.sh ships an explicit list of files. Every local module the shipped code imports must be in that list, or the
container starts and immediately fails with ModuleNotFoundError (this happened once, for consent.py). Offline.
Run:  python3 -I test_deploy_files.py"""
import ast
import re
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
PASSES, FAILS = 0, []


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


def staged(script):
    """{'agent1': {files...}, 'console': {files...}} from the cp lines of 07_deploy.sh."""
    out, current = {}, None
    for line in script.splitlines():
        m = re.match(r"(deploy_\w+)\(\) \{", line)
        if m:
            current = "agent1" if "agent1" in m.group(1) else "console" if "console" in m.group(1) else None
        c = re.search(r'cp "\$HERE"/\{([^}]*)\}', line)
        if c and current:
            out.setdefault(current, set()).update(x.strip() for x in c.group(1).split(","))
    return out


def local_imports(path):
    """Names of repo modules a file imports (top level and inside functions)."""
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return {n for n in names if (HERE / f"{n}.py").exists()}


def main():
    lists = staged((HERE / "07_deploy.sh").read_text())
    check("both deploy targets were found in the script", set(lists) == {"agent1", "console"}, list(lists))
    for target, entry in (("console", "console.py"), ("agent1", "agent1.py")):
        files = lists.get(target, set())
        check(f"{target}: its entry point is shipped", entry in files, sorted(files))
        # follow imports from the entry point through the shipped files
        need, todo = set(), [entry[:-3]]
        while todo:
            mod = todo.pop()
            if mod in need:
                continue
            need.add(mod)
            todo += sorted(local_imports(HERE / f"{mod}.py"))
        missing = sorted(f"{m}.py" for m in need if f"{m}.py" not in files)
        check(f"{target}: every module it imports (directly or indirectly) is shipped", not missing, f"missing {missing}")
    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

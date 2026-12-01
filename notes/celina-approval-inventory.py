#!/usr/bin/env python3
"""Read-only static inventory of syntactic request_bound_approval calls.

Not an exhaustive actuator/approval audit. It does not follow imports, dynamic
calls, indirect references, or establish whether any caller is reachable/safe.
"""
import ast
import csv
import hashlib
from collections import Counter
from pathlib import Path

ROOTS = {"main": Path("/home/user/macubuntu"), "gate": Path("/home/user/celina-gate47")}
OUT = Path("/home/user/celina-approval-callsite-inventory.csv")


def scan(root):
    base = root / "features/celina/celina_pkg"
    result = {}
    occurrence = Counter()
    for file in sorted(base.rglob("*.py")):
        if any(part in {"__pycache__", ".venv", "node_modules"} for part in file.parts):
            continue
        text = file.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(file))
        relative = file.relative_to(root).as_posix()

        class Visitor(ast.NodeVisitor):
            def __init__(self):
                self.scope = []
                self.functions = []

            def visit_ClassDef(self, node):
                self.scope.append(node.name)
                self.generic_visit(node)
                self.scope.pop()

            def visit_FunctionDef(self, node):
                self.scope.append(node.name)
                self.functions.append(node)
                self.generic_visit(node)
                self.functions.pop()
                self.scope.pop()

            visit_AsyncFunctionDef = visit_FunctionDef

            def visit_Call(self, node):
                f = node.func
                if ((isinstance(f, ast.Attribute) and f.attr == "request_bound_approval")
                        or (isinstance(f, ast.Name) and f.id == "request_bound_approval")):
                    scope = ".".join(self.scope) or "<module>"
                    tool = ast.unparse(node.args[0]) if node.args else "<keyword-or-missing>"
                    base_key = (relative, scope, tool)
                    occurrence[base_key] += 1
                    key = (*base_key, occurrence[base_key])
                    func = self.functions[-1] if self.functions else tree
                    normalized = ast.dump(func, include_attributes=False)
                    result[key] = {"line": node.lineno, "expression": ast.unparse(f),
                                   "function_ast_sha256": hashlib.sha256(normalized.encode()).hexdigest()}
                self.generic_visit(node)

        Visitor().visit(tree)
    return result


def main():
    data = {name: scan(root) for name, root in ROOTS.items()}
    keys = sorted(set(data["main"]) | set(data["gate"]))
    columns = ["path", "enclosing_scope", "tool_expression", "occurrence", "main_line", "gate_line",
               "main_callee", "gate_callee", "enclosing_function_ast_equal", "main_function_ast_sha256", "gate_function_ast_sha256"]
    with OUT.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for path, scope, tool, number in keys:
            key = (path, scope, tool, number)
            a, b = data["main"].get(key), data["gate"].get(key)
            writer.writerow({"path": path, "enclosing_scope": scope, "tool_expression": tool, "occurrence": number,
                             "main_line": a["line"] if a else "", "gate_line": b["line"] if b else "",
                             "main_callee": a["expression"] if a else "", "gate_callee": b["expression"] if b else "",
                             "enclosing_function_ast_equal": ("yes" if a["function_ast_sha256"] == b["function_ast_sha256"] else "no") if a and b else "not matched",
                             "main_function_ast_sha256": a["function_ast_sha256"] if a else "",
                             "gate_function_ast_sha256": b["function_ast_sha256"] if b else ""})
    print("main_calls", len(data["main"]), "gate_calls", len(data["gate"]), "union_rows", len(keys))
    print("matched", len(set(data["main"]) & set(data["gate"])))
    print("output", OUT)
    print("sha256", hashlib.sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()

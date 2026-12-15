"""
Code Parsers — Language-specific extraction for Java, TypeScript/Angular, Python.

Extracts: methods (full signatures), parameters, decorators, @Input/@Output,
method-to-method call graph, dependencies.
"""

import re
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field


@dataclass
class MethodInfo:
    name: str
    class_or_module: str
    modifiers: List[str]
    return_type: str
    params: List[Dict[str, str]]  # [{name, type, default}]
    annotations: List[str]
    decorators: List[str]
    line_start: int
    line_end: int
    body_preview: str
    # Angular/TS specific
    inputs: List[str]   # @Input() properties
    outputs: List[str]  # @Output() properties
    lifecycle_hooks: bool


def _extract_java_methods(content: str) -> List[MethodInfo]:
    """Parse Java methods with full signatures."""
    methods = []
    lines = content.split("\n")

    # Find classes
    class_pat = re.compile(r'(?:public\s+)?(?:abstract\s+)?(?:class|interface|enum)\s+(\w+)')
    current_class = ""

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Track current class
        cm = class_pat.search(stripped)
        if cm:
            current_class = cm.group(1)

        # Method: modifiers + return_type + name + (params)
        # Handles: public String execute(), private void init(), @Override public int hashCode()
        method_match = re.search(
            r'((?:@\w+(?:\([^)]*\))?\s*)*)'  # annotations
            r'((?:(?:public|private|protected|static|final|synchronized|abstract|native)\s+)*)'
            r'([\w<>\[\],\s]+?)\s+'  # return type
            r'(\w+)\s*\(([^)]*)\)\s*(?:throws\s+[\w\s,]+)?\s*\{',
            stripped
        )
        if method_match and current_class:
            anns = re.findall(r'@(\w+)', method_match.group(1) or "")
            modifiers = re.findall(r'(public|private|protected|static|final|synchronized|abstract)', method_match.group(2) or "")
            ret_type = (method_match.group(3) or "").strip()
            name = method_match.group(4)
            params_str = method_match.group(5) or ""

            # Parse params: Type name, Type name2, ...
            params = []
            for p in params_str.split(","):
                p = p.strip()
                if not p:
                    continue
                parts = p.split()
                if len(parts) >= 2:
                    ptype = " ".join(parts[:-1])
                    pname = parts[-1]
                    params.append({"name": pname, "type": ptype, "default": ""})
                elif len(parts) == 1:
                    params.append({"name": parts[0], "type": "?", "default": ""})

            # Find body end (brace matching)
            brace_count = 1
            j = i + 1
            body_lines = []
            while j < len(lines) and brace_count > 0:
                for c in lines[j]:
                    if c == "{":
                        brace_count += 1
                    elif c == "}":
                        brace_count -= 1
                body_lines.append(lines[j])
                j += 1
            body_preview = "\n".join(body_lines[:15])[:800]

            methods.append(MethodInfo(
                name=name, class_or_module=current_class,
                modifiers=modifiers, return_type=ret_type, params=params,
                annotations=anns, decorators=[], line_start=i + 1, line_end=j,
                body_preview=body_preview,
                inputs=[], outputs=[], lifecycle_hooks=name in ("ngOnInit", "ngOnDestroy", "ngAfterViewInit", "ngOnChanges", "ngDoCheck")
            ))
            i = j - 1
        i += 1

    return methods


def _extract_ts_methods(content: str) -> List[MethodInfo]:
    """Parse TypeScript/Angular methods, @Input, @Output, lifecycle hooks."""
    methods = []
    lines = content.split("\n")

    class_pat = re.compile(r'(?:export\s+)?(?:class|interface)\s+(\w+)')
    current_class = ""

    # @Input() and @Output() properties
    input_pat = re.compile(r'@Input\(\)\s*(?:readonly\s+)?(\w+)')
    output_pat = re.compile(r'@Output\(\)\s*(?:readonly\s+)?(\w+)')

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        cm = class_pat.search(stripped)
        if cm:
            current_class = cm.group(1)

        # @Input/@Output at class level
        inputs = input_pat.findall(stripped)
        outputs = output_pat.findall(stripped)

        # Method: name(params): returnType { or name(params) {
        method_match = re.search(
            r'(?:async\s+)?'
            r'(?:public|private|protected|readonly)?\s*'
            r'(\w+)\s*\(([^)]*)\)\s*(?::\s*[\w<>\[\]|&\s]+)?\s*\{',
            stripped
        )
        if method_match and (current_class or "function" in stripped.lower() or "=>" in stripped):
            name = method_match.group(1)
            if name in ("if", "for", "while", "switch", "catch", "else"):
                i += 1
                continue
            params_str = method_match.group(2) or ""
            params = []
            for p in params_str.split(","):
                p = p.strip()
                if not p or p.startswith("..."):
                    continue
                if ":" in p:
                    pname, ptype = p.split(":", 1)
                    params.append({"name": pname.strip(), "type": ptype.strip(), "default": ""})
                else:
                    params.append({"name": p, "type": "?", "default": ""})

            # Find body end
            brace_count = 1
            j = i + 1
            body_lines = []
            while j < len(lines) and brace_count > 0:
                for c in lines[j]:
                    if c == "{":
                        brace_count += 1
                    elif c == "}":
                        brace_count -= 1
                body_lines.append(lines[j])
                j += 1
            body_preview = "\n".join(body_lines[:15])[:800]

            lifecycle = name in ("ngOnInit", "ngOnDestroy", "ngAfterViewInit", "ngOnChanges", "ngDoCheck", "ngAfterContentInit", "ngAfterContentChecked", "ngAfterViewChecked")

            methods.append(MethodInfo(
                name=name, class_or_module=current_class or "(module)",
                modifiers=[], return_type="?", params=params,
                annotations=[], decorators=[],
                line_start=i + 1, line_end=j,
                body_preview=body_preview,
                inputs=inputs, outputs=outputs, lifecycle_hooks=lifecycle
            ))
            i = j - 1
        i += 1

    return methods


def _extract_python_methods(content: str) -> List[MethodInfo]:
    """Parse Python methods: def, async def, parameters, decorators."""
    methods = []
    lines = content.split("\n")
    current_class = ""

    class_pat = re.compile(r'^class\s+(\w+)')
    method_pat = re.compile(r'^(\s*)(?:async\s+)?def\s+(\w+)\s*\(([^)]*)\)\s*(?:->\s*([^:]+))?\s*:')

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        cm = class_pat.match(line)
        if cm:
            current_class = cm.group(1)

        # Decorators above def
        decorators = []
        j = i - 1
        while j >= 0 and lines[j].strip().startswith("@"):
            decorators.append(lines[j].strip())
            j -= 1
        decorators.reverse()

        mm = method_pat.match(line)
        if mm:
            name = mm.group(2)
            params_str = mm.group(3) or ""
            ret_ann = (mm.group(4) or "").strip()

            # Parse params: self, x: int, y=1, *args, **kwargs
            params = []
            for p in params_str.split(","):
                p = p.strip()
                if not p or p in ("*", "*args", "**kwargs"):
                    continue
                if "=" in p:
                    pname, default = p.split("=", 1)
                    pname = pname.strip()
                    if ":" in pname:
                        n, t = pname.split(":", 1)
                        params.append({"name": n.strip(), "type": t.strip(), "default": default.strip()})
                    else:
                        params.append({"name": pname, "type": "?", "default": default.strip()})
                elif ":" in p:
                    n, t = p.split(":", 1)
                    params.append({"name": n.strip(), "type": t.strip(), "default": ""})
                else:
                    params.append({"name": p, "type": "?", "default": ""})

            # Find body (indentation-based)
            indent = len(mm.group(1)) if mm.group(1) else 0
            body_lines = []
            j = i + 1
            while j < len(lines):
                next_line = lines[j]
                if next_line.strip() and (len(next_line) - len(next_line.lstrip())) <= indent:
                    break
                body_lines.append(next_line)
                j += 1
            body_preview = "\n".join(body_lines[:15])[:800]

            methods.append(MethodInfo(
                name=name, class_or_module=current_class or "(module)",
                modifiers=[], return_type=ret_ann, params=params,
                annotations=[], decorators=decorators,
                line_start=i + 1, line_end=j,
                body_preview=body_preview,
                inputs=[], outputs=[], lifecycle_hooks=False
            ))
            i = j - 1
        i += 1

    return methods


def _extract_method_calls(body: str, lang: str) -> List[str]:
    """Extract method invocations from a method body."""
    calls = set()
    # obj.method( or this.method( or super.method(
    call_pat = re.compile(r'(?:\.|this\.|super\.)\s*(\w+)\s*\(')
    for m in call_pat.finditer(body):
        calls.add(m.group(1))
    # Standalone method( for same-class calls
    standalone = re.compile(r'\b(\w+)\s*\([^)]*\)')
    for m in standalone.finditer(body):
        name = m.group(1)
        skip = ("if", "for", "while", "switch", "return", "throw", "new", "assert", "yield", "await",
                "print", "len", "str", "int", "dict", "range", "open", "super", "format", "type")
        if name not in skip and len(name) > 1:
            calls.add(name)
    return sorted(calls)


def parse_methods(content: str, language: str) -> List[MethodInfo]:
    """Dispatch to language-specific parser."""
    if language in ("java", "csharp", "cpp", "c"):
        return _extract_java_methods(content)
    if language in ("typescript", "javascript", "tsx", "jsx", "scss"):
        return _extract_ts_methods(content)
    if language == "python":
        return _extract_python_methods(content)
    if language in ("html",):
        return _extract_ts_methods(content)  # Angular templates often have TS-like structure
    return _extract_java_methods(content)  # Fallback for C-like langs


def extract_method_calls_from_methods(methods: List[MethodInfo]) -> Dict[str, List[str]]:
    """Build method -> [called methods] map."""
    result = {}
    for m in methods:
        calls = _extract_method_calls(m.body_preview, "")
        result[f"{m.class_or_module}.{m.name}"] = calls
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# ClassInfo — full class extraction
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class ClassInfo:
    name: str
    extends: str
    implements: List[str]
    fields: List[Dict]
    constructors: List[MethodInfo]
    methods: List[MethodInfo]
    annotations: List[str]
    inner_classes: List[str]
    line_start: int
    line_end: int
    language: str


@dataclass
class APIEndpoint:
    method: str
    path: str
    handler: str
    class_name: str
    params: List[Dict]
    line: int


@dataclass
class ComplexityReport:
    total_lines: int
    code_lines: int
    comment_lines: int
    blank_lines: int
    classes: int
    methods: int
    avg_methods_per_class: float
    max_nesting_depth: int
    cyclomatic_complexity: int
    comment_ratio: float


def parse_classes(content: str, language: str) -> List[ClassInfo]:
    """Extract classes with fields, inheritance, constructors, inner classes."""
    lines = content.split("\n")
    classes: List[ClassInfo] = []

    if language in ("java", "csharp", "cpp", "c"):
        class_pat = re.compile(
            r'((?:@\w+(?:\([^)]*\))?\s*)*)'
            r'(?:(public|private|protected|abstract|static|final)\s+)*'
            r'(class|interface|enum)\s+(\w+)'
            r'(?:\s+extends\s+([\w.]+))?'
            r'(?:\s+implements\s+([\w.,\s]+))?'
        )
        field_pat = re.compile(
            r'^\s*((?:public|private|protected|static|final|volatile|transient)\s+)+'
            r'([\w<>\[\],.?\s]+?)\s+(\w+)\s*(?:=\s*(.+?))?\s*;'
        )
    elif language == "python":
        class_pat = re.compile(r'^class\s+(\w+)(?:\(([^)]*)\))?')
        field_pat = re.compile(r'^\s+self\.(\w+)\s*(?::\s*(\S+))?\s*=')
    else:
        class_pat = re.compile(r'(?:export\s+)?(?:abstract\s+)?(class|interface)\s+(\w+)(?:\s+extends\s+([\w.]+))?(?:\s+implements\s+([\w.,\s]+))?')
        field_pat = re.compile(r'^\s+(?:public|private|protected|readonly)?\s*(\w+)\s*[?!]?\s*:\s*(.+?)\s*[;=]')

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if language == "python":
            cm = class_pat.match(line)
            if cm:
                cname = cm.group(1)
                bases_str = cm.group(2) or ""
                extends = bases_str.split(",")[0].strip() if bases_str else ""
                implements = [b.strip() for b in bases_str.split(",")[1:]] if "," in bases_str else []
                anns = []
                j = i - 1
                while j >= 0 and lines[j].strip().startswith("@"):
                    anns.append(lines[j].strip().lstrip("@"))
                    j -= 1

                indent = len(line) - len(line.lstrip())
                class_end = i + 1
                fields = []
                while class_end < len(lines):
                    next_l = lines[class_end]
                    if next_l.strip() and (len(next_l) - len(next_l.lstrip())) <= indent and class_end > i + 1:
                        break
                    fm = field_pat.search(next_l)
                    if fm:
                        fields.append({"name": fm.group(1), "type": fm.group(2) or "?", "modifiers": [], "line": class_end + 1})
                    class_end += 1

                class_content = "\n".join(lines[i:class_end])
                methods = _extract_python_methods(class_content)
                for m in methods:
                    m.line_start += i
                    m.line_end += i
                constructors = [m for m in methods if m.name == "__init__"]
                other_methods = [m for m in methods if m.name != "__init__"]
                inner = re.findall(r'^\s{4,}class\s+(\w+)', class_content, re.MULTILINE)

                classes.append(ClassInfo(
                    name=cname, extends=extends, implements=implements,
                    fields=fields, constructors=constructors, methods=other_methods,
                    annotations=anns, inner_classes=inner,
                    line_start=i + 1, line_end=class_end, language=language
                ))
                i = class_end - 1

        elif language in ("java", "csharp", "cpp", "c"):
            cm = class_pat.search(stripped)
            if cm:
                anns = re.findall(r'@(\w+)', cm.group(1) or "")
                cname = cm.group(4)
                extends = cm.group(5) or ""
                impl_str = cm.group(6) or ""
                implements = [x.strip() for x in impl_str.split(",") if x.strip()]

                brace_count = 0
                found_brace = False
                class_start = i
                for c in stripped:
                    if c == "{":
                        brace_count += 1
                        found_brace = True
                    elif c == "}":
                        brace_count -= 1
                if not found_brace:
                    i += 1
                    if i < len(lines):
                        for c in lines[i]:
                            if c == "{":
                                brace_count += 1
                                found_brace = True
                            elif c == "}":
                                brace_count -= 1

                class_end = i + 1
                while class_end < len(lines) and brace_count > 0:
                    for c in lines[class_end]:
                        if c == "{":
                            brace_count += 1
                        elif c == "}":
                            brace_count -= 1
                    class_end += 1

                class_body = "\n".join(lines[class_start:class_end])
                fields = []
                for li, bl in enumerate(lines[class_start:class_end], class_start + 1):
                    fm = field_pat.match(bl)
                    if fm:
                        fields.append({
                            "name": fm.group(3), "type": fm.group(2).strip(),
                            "modifiers": re.findall(r'(public|private|protected|static|final)', fm.group(1)),
                            "line": li
                        })

                methods = _extract_java_methods(class_body)
                for m in methods:
                    m.line_start += class_start
                    m.line_end += class_start
                constructors = [m for m in methods if m.name == cname]
                other_methods = [m for m in methods if m.name != cname]
                inner = re.findall(r'(?:class|interface|enum)\s+(\w+)', class_body)
                inner = [x for x in inner if x != cname]

                classes.append(ClassInfo(
                    name=cname, extends=extends, implements=implements,
                    fields=fields, constructors=constructors, methods=other_methods,
                    annotations=anns, inner_classes=inner,
                    line_start=class_start + 1, line_end=class_end, language=language
                ))
                i = class_end - 1
        else:
            cm = class_pat.search(stripped)
            if cm:
                kind = cm.group(1)
                cname = cm.group(2)
                extends = cm.group(3) or ""
                impl_str = cm.group(4) or ""
                implements = [x.strip() for x in impl_str.split(",") if x.strip()]

                brace_count = stripped.count("{") - stripped.count("}")
                class_end = i + 1
                while class_end < len(lines) and brace_count > 0:
                    brace_count += lines[class_end].count("{") - lines[class_end].count("}")
                    class_end += 1

                class_body = "\n".join(lines[i:class_end])
                methods = _extract_ts_methods(class_body)
                for m in methods:
                    m.line_start += i
                    m.line_end += i

                fields = []
                for li, bl in enumerate(lines[i:class_end], i + 1):
                    fm = field_pat.match(bl)
                    if fm:
                        fields.append({"name": fm.group(1), "type": fm.group(2).strip(), "modifiers": [], "line": li})

                classes.append(ClassInfo(
                    name=cname, extends=extends, implements=implements,
                    fields=fields, constructors=[], methods=methods,
                    annotations=[], inner_classes=[],
                    line_start=i + 1, line_end=class_end, language=language
                ))
                i = class_end - 1
        i += 1
    return classes


def build_class_hierarchy(classes: List[ClassInfo]) -> Dict:
    """Build parent->children adjacency list and ASCII tree."""
    children: Dict[str, List[str]] = {}
    parents: Dict[str, str] = {}
    all_names = {c.name for c in classes}

    for c in classes:
        if c.extends:
            children.setdefault(c.extends, []).append(c.name)
            parents[c.name] = c.extends
        for iface in c.implements:
            children.setdefault(iface, []).append(c.name)

    roots = [c.name for c in classes if c.name not in parents]
    ext_roots = [n for n in children if n not in all_names]

    def _tree(node, prefix="", is_last=True):
        connector = "+-- " if is_last else "|-- "
        marker = "(ext)" if node not in all_names else ""
        result = [f"{prefix}{connector}{node} {marker}".rstrip()]
        kids = children.get(node, [])
        for idx, kid in enumerate(kids):
            ext = "    " if is_last else "|   "
            result.extend(_tree(kid, prefix + ext, idx == len(kids) - 1))
        return result

    tree_lines = []
    top_level = ext_roots + roots
    for idx, root in enumerate(sorted(set(top_level))):
        tree_lines.extend(_tree(root, "", idx == len(top_level) - 1))

    return {
        "children": children,
        "parents": parents,
        "roots": roots,
        "tree_ascii": "\n".join(tree_lines) if tree_lines else "(no hierarchy detected)",
    }


def compute_complexity(content: str, language: str) -> ComplexityReport:
    """LOC analysis + cyclomatic complexity estimation."""
    lines = content.split("\n")
    total = len(lines)
    blank = sum(1 for l in lines if not l.strip())

    comment_patterns = {
        "java": (r'^\s*//', r'/\*', r'\*/'),
        "python": (r'^\s*#', r'"""', r'"""'),
        "typescript": (r'^\s*//', r'/\*', r'\*/'),
    }
    pats = comment_patterns.get(language, comment_patterns["java"])
    single_pat = re.compile(pats[0])

    comment = 0
    in_block = False
    for l in lines:
        s = l.strip()
        if in_block:
            comment += 1
            if pats[2] in s:
                in_block = False
            continue
        if single_pat.match(s):
            comment += 1
        elif pats[1] in s:
            comment += 1
            if pats[2] not in s:
                in_block = True

    code = total - blank - comment
    classes_found = len(re.findall(r'(?:class|interface|enum)\s+\w+', content))
    methods_found = len(parse_methods(content, language))
    avg = methods_found / max(classes_found, 1)

    branch_keywords = r'\b(if|else if|elif|for|while|case|catch|except|&&|\|\|)\b'
    cyclomatic = len(re.findall(branch_keywords, content)) + 1

    max_depth = 0
    current_depth = 0
    for l in lines:
        current_depth += l.count("{") - l.count("}")
        if language == "python":
            indent = len(l) - len(l.lstrip())
            current_depth = max(current_depth, indent // 4)
        max_depth = max(max_depth, current_depth)

    return ComplexityReport(
        total_lines=total, code_lines=code, comment_lines=comment, blank_lines=blank,
        classes=classes_found, methods=methods_found,
        avg_methods_per_class=round(avg, 1),
        max_nesting_depth=max_depth, cyclomatic_complexity=cyclomatic,
        comment_ratio=round(comment / max(code, 1), 2),
    )


def extract_api_endpoints(content: str, language: str) -> List[APIEndpoint]:
    """Extract REST API endpoints from Spring/Flask/Express/FastAPI."""
    endpoints: List[APIEndpoint] = []
    lines = content.split("\n")

    if language in ("java", "csharp"):
        class_path = ""
        current_class = ""
        rm = re.search(r'@RequestMapping\(["\']([^"\']+)', content)
        if rm:
            class_path = rm.group(1)
        cm = re.search(r'class\s+(\w+)', content)
        if cm:
            current_class = cm.group(1)

        for i, line in enumerate(lines):
            s = line.strip()
            for method, pat in [
                ("GET", r'@GetMapping\(["\']([^"\']+)'),
                ("POST", r'@PostMapping\(["\']([^"\']+)'),
                ("PUT", r'@PutMapping\(["\']([^"\']+)'),
                ("DELETE", r'@DeleteMapping\(["\']([^"\']+)'),
                ("PATCH", r'@PatchMapping\(["\']([^"\']+)'),
                ("GET", r'@RequestMapping\(\s*value\s*=\s*["\']([^"\']+)["\'].*method\s*=.*GET'),
                ("POST", r'@RequestMapping\(\s*value\s*=\s*["\']([^"\']+)["\'].*method\s*=.*POST'),
            ]:
                m = re.search(pat, s)
                if m:
                    path = class_path + m.group(1)
                    handler = ""
                    for j in range(i + 1, min(i + 5, len(lines))):
                        hm = re.search(r'(?:public|private)\s+\S+\s+(\w+)\s*\(', lines[j])
                        if hm:
                            handler = hm.group(1)
                            break
                    params = []
                    for j in range(i, min(i + 5, len(lines))):
                        for pm in re.finditer(r'@PathVariable.*?(\w+)\s*[,)]', lines[j]):
                            params.append({"name": pm.group(1), "source": "path"})
                        for pm in re.finditer(r'@RequestParam.*?(\w+)\s*[,)]', lines[j]):
                            params.append({"name": pm.group(1), "source": "query"})
                        for pm in re.finditer(r'@RequestBody\s+\S+\s+(\w+)', lines[j]):
                            params.append({"name": pm.group(1), "source": "body"})
                    endpoints.append(APIEndpoint(
                        method=method, path=path, handler=handler,
                        class_name=current_class, params=params, line=i + 1
                    ))

    elif language == "python":
        current_class = ""
        for i, line in enumerate(lines):
            s = line.strip()
            for method, pat in [
                ("GET", r'@\w+\.(?:get|route)\s*\(\s*["\']([^"\']+)'),
                ("POST", r'@\w+\.post\s*\(\s*["\']([^"\']+)'),
                ("PUT", r'@\w+\.put\s*\(\s*["\']([^"\']+)'),
                ("DELETE", r'@\w+\.delete\s*\(\s*["\']([^"\']+)'),
                ("PATCH", r'@\w+\.patch\s*\(\s*["\']([^"\']+)'),
            ]:
                m = re.search(pat, s)
                if m:
                    path = m.group(1)
                    if "route" in s:
                        mm = re.search(r'methods\s*=\s*\[([^\]]+)\]', s)
                        if mm:
                            method = mm.group(1).strip().strip("'\"").upper()
                    handler = ""
                    for j in range(i + 1, min(i + 3, len(lines))):
                        hm = re.search(r'def\s+(\w+)', lines[j])
                        if hm:
                            handler = hm.group(1)
                            break
                    endpoints.append(APIEndpoint(
                        method=method, path=path, handler=handler,
                        class_name=current_class, params=[], line=i + 1
                    ))

    elif language in ("typescript", "javascript"):
        for i, line in enumerate(lines):
            s = line.strip()
            for method, pat in [
                ("GET", r'(?:router|app)\.get\s*\(\s*["\']([^"\']+)'),
                ("POST", r'(?:router|app)\.post\s*\(\s*["\']([^"\']+)'),
                ("PUT", r'(?:router|app)\.put\s*\(\s*["\']([^"\']+)'),
                ("DELETE", r'(?:router|app)\.delete\s*\(\s*["\']([^"\']+)'),
                ("GET", r"@Get\s*\(\s*['\"]([^'\"]+)"),
                ("POST", r"@Post\s*\(\s*['\"]([^'\"]+)"),
            ]:
                m = re.search(pat, s)
                if m:
                    endpoints.append(APIEndpoint(
                        method=method, path=m.group(1), handler="",
                        class_name="", params=[], line=i + 1
                    ))

    return endpoints


def extract_constants_and_enums(content: str, language: str) -> List[Dict]:
    """Extract constants, enums, static final values."""
    results = []
    lines = content.split("\n")

    if language in ("java", "csharp"):
        for i, line in enumerate(lines):
            m = re.search(r'(?:static\s+final|final\s+static)\s+([\w<>\[\]]+)\s+(\w+)\s*=\s*(.+?)\s*;', line)
            if m:
                results.append({"name": m.group(2), "type": m.group(1), "value": m.group(3)[:80], "kind": "constant", "line": i + 1})
        for m in re.finditer(r'enum\s+(\w+)\s*\{([^}]+)\}', content, re.DOTALL):
            vals = [v.strip().split("(")[0].split("{")[0].strip() for v in m.group(2).split(",") if v.strip()]
            results.append({"name": m.group(1), "type": "enum", "value": ", ".join(vals[:20]), "kind": "enum", "line": 0})

    elif language == "python":
        for i, line in enumerate(lines):
            m = re.match(r'^([A-Z][A-Z_0-9]+)\s*(?::\s*\S+\s*)?=\s*(.+)', line)
            if m:
                results.append({"name": m.group(1), "type": "?", "value": m.group(2).strip()[:80], "kind": "constant", "line": i + 1})
        for m in re.finditer(r'class\s+(\w+)\s*\(\s*(?:Enum|IntEnum|StrEnum)\s*\)', content):
            results.append({"name": m.group(1), "type": "enum", "value": "", "kind": "enum", "line": 0})

    elif language in ("typescript", "javascript"):
        for i, line in enumerate(lines):
            m = re.match(r'^\s*(?:export\s+)?const\s+([A-Z][A-Z_0-9]+)\s*(?::\s*\S+\s*)?=\s*(.+)', line)
            if m:
                results.append({"name": m.group(1), "type": "?", "value": m.group(2).strip()[:80], "kind": "constant", "line": i + 1})
        for m in re.finditer(r'enum\s+(\w+)\s*\{([^}]+)\}', content):
            vals = [v.strip().split("=")[0].strip() for v in m.group(2).split(",") if v.strip()]
            results.append({"name": m.group(1), "type": "enum", "value": ", ".join(vals[:20]), "kind": "enum", "line": 0})

    return results


def extract_sql_queries(content: str) -> List[Dict]:
    """Find SQL string literals in any language."""
    results = []
    sql_keywords = re.compile(r'\b(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|MERGE)\b', re.IGNORECASE)
    lines = content.split("\n")

    string_pat = re.compile(r'''(?:"([^"]{10,})"|'([^']{10,})'|`([^`]{10,})`)''')
    for i, line in enumerate(lines):
        for m in string_pat.finditer(line):
            val = m.group(1) or m.group(2) or m.group(3)
            if sql_keywords.search(val):
                sql_type = sql_keywords.search(val).group(1).upper()
                results.append({"query": val[:200], "type": sql_type, "line": i + 1})

    multiline_pat = re.compile(r'"""(.*?)"""|\'\'\'(.*?)\'\'\'', re.DOTALL)
    for m in multiline_pat.finditer(content):
        val = m.group(1) or m.group(2)
        if sql_keywords.search(val):
            sql_type = sql_keywords.search(val).group(1).upper()
            line_num = content[:m.start()].count("\n") + 1
            results.append({"query": val[:200], "type": sql_type, "line": line_num})

    return results


def extract_design_patterns(content: str, language: str) -> List[Dict]:
    """Detect common design patterns via structural heuristics."""
    patterns = []

    if re.search(r'private\s+static\s+\w+\s+instance|getInstance\s*\(', content):
        patterns.append({"pattern": "Singleton", "evidence": "private static instance + getInstance()"})
    if re.search(r'(?:Factory|Creator)\s*{|create\w+\s*\([^)]*\)\s*(?::\s*\w+)?\s*{', content):
        patterns.append({"pattern": "Factory", "evidence": "Factory class or create*() method"})
    if re.search(r'\.build\(\)|Builder\s*{|\.set\w+\([^)]*\)\s*(?::\s*this)?', content):
        patterns.append({"pattern": "Builder", "evidence": ".build() or Builder class with setters returning this"})
    if re.search(r'(?:Observer|Listener|Subscriber)\s*{|addEventListener|subscribe\s*\(|on\w+\s*\(\s*(?:callback|handler|listener)', content):
        patterns.append({"pattern": "Observer", "evidence": "Observer/Listener/Subscriber interface or addEventListener"})
    if re.search(r'(?:Strategy|Policy)\s*{|setStrategy\s*\(|execute\s*\(\)', content):
        patterns.append({"pattern": "Strategy", "evidence": "Strategy interface or setStrategy()"})
    if re.search(r'(?:Repository|Dao|DAO)\s*{|@Repository', content):
        patterns.append({"pattern": "Repository/DAO", "evidence": "Repository or DAO class"})
    if re.search(r'(?:Decorator|Wrapper)\s*{|super\.\w+\(', content) and re.search(r'implements\s+\w+|extends\s+\w+', content):
        patterns.append({"pattern": "Decorator", "evidence": "Wrapper extending/implementing same interface"})

    return patterns

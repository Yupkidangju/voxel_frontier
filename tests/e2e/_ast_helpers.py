"""AST 기반 정적 보안·격리·카탈로그·이벤트·번역(i18n) 검사 유틸리티.

외부 게임 엔진(`ursina`/`panda3d`/`direct`)을 전혀 import 하지 않으며,
문자열 단순 검색 오탐(예: `execute_craft`, 주석, 독스트링) 없이 실제 AST 노드만 검사한다.
"""

from __future__ import annotations

import ast
import io
import json
from pathlib import Path
import re
import string
import tokenize

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
PKG_ROOT = SRC_ROOT / "voxel_frontier"
TESTS_E2E_ROOT = Path(__file__).resolve().parent

ISOLATED_PACKAGES = ("core", "data", "world", "game", "audio")
FORBIDDEN_ENGINE_MODULES = frozenset({"ursina", "panda3d", "direct"})

BANNED_CALL_NAMES = frozenset({"__import__", "exec", "eval"})
BANNED_SERIALIZER_MODULES = frozenset({"pickle", "_pickle", "cPickle", "marshal", "shelve"})
BANNED_LOADER_MODULES = frozenset({"runpy"})
BANNED_DYNAMIC_MODULES = BANNED_SERIALIZER_MODULES | BANNED_LOADER_MODULES
BANNED_ALL_NAMES = BANNED_CALL_NAMES | BANNED_SERIALIZER_MODULES

_VERSION_TAG_RE = re.compile(r"\[v\d+\.\d+\.\d+\]")
_HANGUL_RE = re.compile(r"[가-힣]")


def iter_python_files(root: Path) -> list[Path]:
    """지정 디렉터리 하위의 모든 파이썬 파일을 정렬된 경로 목록으로 반환한다."""
    return sorted(p for p in root.rglob("*.py") if p.is_file())


def _eval_static_int(node: ast.AST | None) -> int | None:
    """정수 리터럴 및 단순 단항 부호(`-1`)를 평가한다."""
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _eval_static_int(node.operand)
        if inner is not None:
            return -inner
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
        return _eval_static_int(node.operand)
    return None


def _eval_static_str(node: ast.AST | None, str_env: dict[str, str] | None = None) -> str | None:
    """정적 문자열 표현식(리터럴, `+`, `.join`, f-string, 슬라이스, `bytes.decode`, 지역 변수)을 평가한다."""
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and str_env is not None and node.id in str_env:
        return str_env[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _eval_static_str(node.left, str_env)
        right = _eval_static_str(node.right, str_env)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for val in node.values:
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                parts.append(val.value)
            elif isinstance(val, ast.FormattedValue) and val.format_spec is None:
                part = _eval_static_str(val.value, str_env)
                if part is None:
                    return None
                parts.append(part)
            else:
                return None
        return "".join(parts)
    if isinstance(node, ast.Subscript):
        base = _eval_static_str(node.value, str_env)
        if base is None:
            return None
        if isinstance(node.slice, ast.Slice):
            lower = _eval_static_int(node.slice.lower)
            upper = _eval_static_int(node.slice.upper)
            step = _eval_static_int(node.slice.step)
            if node.slice.lower is not None and lower is None:
                return None
            if node.slice.upper is not None and upper is None:
                return None
            if node.slice.step is not None and step is None:
                return None
            if step == 0:
                return None
            return base[slice(lower, upper, step)]
        idx = _eval_static_int(node.slice)
        if idx is not None and -len(base) <= idx < len(base):
            return base[idx]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        # sep.join(["a", "b"])
        if node.func.attr == "join" and len(node.args) == 1 and not node.keywords:
            sep = _eval_static_str(node.func.value, str_env)
            seq = node.args[0]
            if sep is not None and isinstance(seq, (ast.List, ast.Tuple)):
                items: list[str] = []
                for elt in seq.elts:
                    part = _eval_static_str(elt, str_env)
                    if part is None:
                        return None
                    items.append(part)
                return sep.join(items)
        # bytes([...]).decode(...) / b"...".decode(...)
        if node.func.attr == "decode":
            raw_bytes: bytes | None = None
            target = node.func.value
            if isinstance(target, ast.Constant) and isinstance(target.value, (bytes, bytearray)):
                raw_bytes = bytes(target.value)
            elif (
                isinstance(target, ast.Call)
                and isinstance(target.func, ast.Name)
                and target.func.id == "bytes"
                and len(target.args) == 1
                and isinstance(target.args[0], (ast.List, ast.Tuple))
            ):
                nums: list[int] = []
                for elt in target.args[0].elts:
                    iv = _eval_static_int(elt)
                    if iv is None or not (0 <= iv <= 255):
                        nums = []
                        break
                    nums.append(iv)
                if len(nums) == len(target.args[0].elts):
                    raw_bytes = bytes(nums)
            if raw_bytes is not None:
                enc = "utf-8"
                if node.args:
                    enc_val = _eval_static_str(node.args[0], str_env)
                    if enc_val is None:
                        return None
                    enc = enc_val
                try:
                    return raw_bytes.decode(enc)
                except (LookupError, UnicodeDecodeError):
                    return None
    return None


def _const_str(node: ast.AST | None) -> str | None:
    """하위 호환용 정적 문자열 평가 헬퍼."""
    return _eval_static_str(node, None)


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    """모듈/클래스/함수 본문 첫 독스트링 Constant 노드 ID 집합을 반환한다."""
    doc_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                doc_ids.add(id(first.value))
    return doc_ids


def _get_call_arg(node: ast.Call, pos: int, kw_name: str) -> ast.AST | None:
    """위치 인자 또는 키워드 인자(예: `name=`)에서 식 노드를 추출한다."""
    if len(node.args) > pos:
        return node.args[pos]
    for kw in node.keywords:
        if kw.arg == kw_name:
            return kw.value
    return None


def _is_importlib_util_obj(
    node: ast.AST,
    importlib_aliases: set[str],
    importlib_util_aliases: set[str],
) -> bool:
    """`importlib.util` 또는 그 별칭 노드인지 판별한다."""
    if isinstance(node, ast.Name) and node.id in importlib_util_aliases:
        return True
    if (
        isinstance(node, ast.Attribute)
        and node.attr == "util"
        and isinstance(node.value, ast.Name)
        and node.value.id in importlib_aliases
    ):
        return True
    return False


def _is_sys_modules_expr(
    node: ast.AST,
    sys_aliases: set[str],
    sys_modules_aliases: set[str],
    getattr_aliases: set[str],
    builtins_aliases: set[str],
    str_env: dict[str, str],
) -> bool:
    """`sys.modules`, 그 별칭 또는 `getattr(sys, 'modules')` 표현식인지 판별한다."""
    if isinstance(node, ast.Name) and node.id in sys_modules_aliases:
        return True
    if isinstance(node, ast.Attribute) and node.attr == "modules":
        if isinstance(node.value, ast.Name) and node.value.id in sys_aliases:
            return True
    if isinstance(node, ast.Call):
        fn = node.func
        is_ga = (isinstance(fn, ast.Name) and fn.id in getattr_aliases) or (
            isinstance(fn, ast.Attribute)
            and fn.attr == "getattr"
            and isinstance(fn.value, ast.Name)
            and (fn.value.id in builtins_aliases or fn.value.id == "__builtins__")
        )
        if is_ga:
            tgt = _get_call_arg(node, 0, "object")
            attr = _eval_static_str(_get_call_arg(node, 1, "name"), str_env)
            if isinstance(tgt, ast.Name) and tgt.id in sys_aliases and attr == "modules":
                return True
    return False


def _is_dict_lookup_call(node: ast.Call) -> bool:
    """`dict.get(mapping, key)` 또는 `dict.__getitem__(mapping, key)` 호출인지 판별한다."""
    fn = node.func
    return (
        isinstance(fn, ast.Attribute)
        and fn.attr in ("get", "__getitem__")
        and isinstance(fn.value, ast.Name)
        and fn.value.id == "dict"
        and len(node.args) >= 2
    )


def _collect_aliases(
    tree: ast.AST,
) -> tuple[
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    set[str],
    dict[str, str],
]:
    """단순 import/대입 별칭과 상수 문자열 변수 바인딩을 수집한다."""
    builtins_aliases: set[str] = {"builtins"}
    builtins_dict_aliases: set[str] = set()
    globals_dict_aliases: set[str] = set()
    importlib_aliases: set[str] = {"importlib"}
    importlib_util_aliases: set[str] = set()
    import_module_aliases: set[str] = set()
    find_spec_aliases: set[str] = set()
    spec_from_file_aliases: set[str] = set()
    pkgutil_aliases: set[str] = {"pkgutil"}
    get_loader_aliases: set[str] = set()
    getattr_aliases: set[str] = {"getattr"}
    sys_aliases: set[str] = {"sys"}
    sys_modules_aliases: set[str] = set()
    operator_aliases: set[str] = {"operator"}
    attrgetter_aliases: set[str] = set()
    functools_aliases: set[str] = {"functools"}
    partial_aliases: set[str] = set()
    serializer_aliases: set[str] = set(BANNED_SERIALIZER_MODULES)
    str_env: dict[str, str] = {}

    def is_globals_dict_expr(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in globals_dict_aliases:
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in ("globals", "locals", "vars") and not node.args:
                return True
        return False

    def is_sys_modules_expr(node: ast.AST) -> bool:
        return _is_sys_modules_expr(
            node,
            sys_aliases,
            sys_modules_aliases,
            getattr_aliases,
            builtins_aliases,
            str_env,
        )

    def is_builtins_ref(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and (node.id in builtins_aliases or node.id == "__builtins__"):
            return True
        if isinstance(node, ast.Subscript):
            key = _eval_static_str(node.slice, str_env)
            if key == "__builtins__" and is_globals_dict_expr(node.value):
                return True
            if key == "builtins" and is_sys_modules_expr(node.value):
                return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "vars":
            if node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in builtins_aliases:
                return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            key_val = _eval_static_str(_get_call_arg(node, 0, "key"), str_env)
            if is_sys_modules_expr(node.func.value) and key_val == "builtins":
                return True
            if is_globals_dict_expr(node.func.value) and key_val == "__builtins__":
                return True
        if isinstance(node, ast.Call) and _is_dict_lookup_call(node):
            key_val = _eval_static_str(node.args[1], str_env)
            if is_globals_dict_expr(node.args[0]) and key_val == "__builtins__":
                return True
            if is_sys_modules_expr(node.args[0]) and key_val == "builtins":
                return True
        return False

    def is_builtins_dict_ref(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in builtins_dict_aliases:
            return True
        if isinstance(node, ast.Attribute) and node.attr == "__dict__" and is_builtins_ref(node.value):
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "vars":
            if node.args and is_builtins_ref(node.args[0]):
                return True
        return False

    # 1차: import 문 수집
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                root = parts[0]
                bound = alias.asname or root
                if alias.name == "importlib.util":
                    bound_util = alias.asname or alias.name
                    importlib_util_aliases.add(bound_util)
                if root == "builtins":
                    builtins_aliases.add(bound)
                elif root == "importlib":
                    importlib_aliases.add(bound)
                elif root == "sys":
                    sys_aliases.add(bound)
                elif root == "operator":
                    operator_aliases.add(bound)
                elif root == "functools":
                    functools_aliases.add(bound)
                elif root == "pkgutil":
                    pkgutil_aliases.add(bound)
                elif root in BANNED_SERIALIZER_MODULES:
                    serializer_aliases.add(bound)
        elif isinstance(node, ast.ImportFrom):
            full_mod = node.module or ""
            mod = full_mod.split(".")[0]
            if full_mod == "importlib":
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if alias.name == "import_module":
                        import_module_aliases.add(bound)
                    elif alias.name == "util":
                        importlib_util_aliases.add(bound)
            elif full_mod == "importlib.util":
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if alias.name == "find_spec":
                        find_spec_aliases.add(bound)
                    elif alias.name == "spec_from_file_location":
                        spec_from_file_aliases.add(bound)
            elif full_mod == "pkgutil":
                for alias in node.names:
                    if alias.name == "get_loader":
                        get_loader_aliases.add(alias.asname or alias.name)
            elif mod == "builtins":
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if alias.name == "getattr":
                        getattr_aliases.add(bound)
                    elif alias.name == "__dict__":
                        builtins_dict_aliases.add(bound)
            elif mod == "sys":
                for alias in node.names:
                    if alias.name == "modules":
                        sys_modules_aliases.add(alias.asname or alias.name)
            elif mod == "operator":
                for alias in node.names:
                    if alias.name == "attrgetter":
                        attrgetter_aliases.add(alias.asname or alias.name)
            elif mod == "functools":
                for alias in node.names:
                    if alias.name == "partial":
                        partial_aliases.add(alias.asname or alias.name)

    # 2차: 대입 기반 전파 (2회 고정점 근사)
    assign_nodes: list[tuple[ast.expr, ast.expr]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                assign_nodes.append((tgt, node.value))
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            assign_nodes.append((node.target, node.value))
        elif isinstance(node, ast.NamedExpr):
            assign_nodes.append((node.target, node.value))

    for _ in range(3):
        for tgt, val in assign_nodes:
            if not isinstance(tgt, ast.Name):
                continue
            name = tgt.id
            sval = _eval_static_str(val, str_env)
            if sval is not None:
                str_env[name] = sval
            if is_globals_dict_expr(val):
                globals_dict_aliases.add(name)
            if is_builtins_dict_ref(val):
                builtins_dict_aliases.add(name)
            if is_builtins_ref(val):
                builtins_aliases.add(name)
            if is_sys_modules_expr(val):
                sys_modules_aliases.add(name)
            if isinstance(val, ast.Name):
                if val.id in importlib_aliases:
                    importlib_aliases.add(name)
                if val.id in import_module_aliases:
                    import_module_aliases.add(name)
                if val.id in getattr_aliases:
                    getattr_aliases.add(name)
                if val.id in serializer_aliases:
                    serializer_aliases.add(name)
                if val.id in attrgetter_aliases:
                    attrgetter_aliases.add(name)
                if val.id in partial_aliases:
                    partial_aliases.add(name)
                if val.id in importlib_util_aliases:
                    importlib_util_aliases.add(name)
                if val.id in find_spec_aliases:
                    find_spec_aliases.add(name)
                if val.id in spec_from_file_aliases:
                    spec_from_file_aliases.add(name)
                if val.id in get_loader_aliases:
                    get_loader_aliases.add(name)
            if isinstance(val, ast.Attribute):
                if val.attr == "import_module" and isinstance(val.value, ast.Name) and val.value.id in importlib_aliases:
                    import_module_aliases.add(name)
                elif val.attr == "util" and isinstance(val.value, ast.Name) and val.value.id in importlib_aliases:
                    importlib_util_aliases.add(name)
                elif val.attr == "find_spec" and _is_importlib_util_obj(val.value, importlib_aliases, importlib_util_aliases):
                    find_spec_aliases.add(name)
                elif val.attr == "spec_from_file_location" and _is_importlib_util_obj(val.value, importlib_aliases, importlib_util_aliases):
                    spec_from_file_aliases.add(name)
                elif val.attr == "get_loader" and isinstance(val.value, ast.Name) and val.value.id in pkgutil_aliases:
                    get_loader_aliases.add(name)
                elif val.attr == "getattr" and is_builtins_ref(val.value):
                    getattr_aliases.add(name)
                elif val.attr == "attrgetter" and isinstance(val.value, ast.Name) and val.value.id in operator_aliases:
                    attrgetter_aliases.add(name)
                elif val.attr == "partial" and isinstance(val.value, ast.Name) and val.value.id in functools_aliases:
                    partial_aliases.add(name)
            if isinstance(val, ast.Call):
                fn = val.func
                if isinstance(fn, ast.Name) and fn.id in getattr_aliases:
                    target_arg = _get_call_arg(val, 0, "object")
                    attr_arg = _get_call_arg(val, 1, "name")
                    attr_s = _eval_static_str(attr_arg, str_env)
                    if isinstance(target_arg, ast.Name) and target_arg.id in importlib_aliases and attr_s == "import_module":
                        import_module_aliases.add(name)
                    if target_arg is not None and is_builtins_ref(target_arg) and attr_s == "getattr":
                        getattr_aliases.add(name)

    return (
        builtins_aliases,
        builtins_dict_aliases,
        globals_dict_aliases,
        importlib_aliases,
        importlib_util_aliases,
        import_module_aliases,
        find_spec_aliases,
        spec_from_file_aliases,
        pkgutil_aliases,
        get_loader_aliases,
        getattr_aliases,
        sys_aliases,
        sys_modules_aliases,
        operator_aliases,
        attrgetter_aliases,
        partial_aliases,
        str_env,
    )


def scan_security_ast(
    source: str,
    filename: str = "<string>",
    *,
    allow_dynamic_sys_modules: bool = False,
) -> list[tuple[int, str]]:
    """소스 내 `__import__`/`exec`/`eval`/`pickle`/`marshal`/`shelve` 사용 및 우회 패턴을 AST로 검출한다."""
    tree = ast.parse(source, filename=filename)
    findings: list[tuple[int, str]] = []

    (
        builtins_aliases,
        builtins_dict_aliases,
        globals_dict_aliases,
        importlib_aliases,
        importlib_util_aliases,
        import_module_aliases,
        find_spec_aliases,
        spec_from_file_aliases,
        pkgutil_aliases,
        get_loader_aliases,
        getattr_aliases,
        sys_aliases,
        sys_modules_aliases,
        operator_aliases,
        attrgetter_aliases,
        partial_aliases,
        str_env,
    ) = _collect_aliases(tree)

    # 별도 serializer/functools 별칭 보강
    serializer_aliases: set[str] = set(BANNED_SERIALIZER_MODULES)
    functools_aliases: set[str] = {"functools"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                bound = alias.asname or root
                if root in BANNED_SERIALIZER_MODULES:
                    serializer_aliases.add(bound)
                elif root == "functools":
                    functools_aliases.add(bound)

    def is_globals_dict_expr(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in globals_dict_aliases:
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in ("globals", "locals", "vars") and not node.args:
                return True
        return False

    def is_sys_modules_expr(node: ast.AST) -> bool:
        return _is_sys_modules_expr(
            node,
            sys_aliases,
            sys_modules_aliases,
            getattr_aliases,
            builtins_aliases,
            str_env,
        )

    def is_builtins_expr(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and (node.id in builtins_aliases or node.id == "__builtins__"):
            return True
        if isinstance(node, ast.Subscript):
            key = _eval_static_str(node.slice, str_env)
            if key == "__builtins__" and is_globals_dict_expr(node.value):
                return True
            if key == "builtins" and is_sys_modules_expr(node.value):
                return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "vars":
            if node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in builtins_aliases:
                return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            key_val = _eval_static_str(_get_call_arg(node, 0, "key"), str_env)
            if is_sys_modules_expr(node.func.value) and key_val == "builtins":
                return True
            if is_globals_dict_expr(node.func.value) and key_val == "__builtins__":
                return True
        if isinstance(node, ast.Call) and _is_dict_lookup_call(node):
            key_val = _eval_static_str(node.args[1], str_env)
            if is_globals_dict_expr(node.args[0]) and key_val == "__builtins__":
                return True
            if is_sys_modules_expr(node.args[0]) and key_val == "builtins":
                return True
        return False

    def is_builtins_dict_expr(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in builtins_dict_aliases:
            return True
        if isinstance(node, ast.Attribute) and node.attr == "__dict__" and is_builtins_expr(node.value):
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "vars":
            if node.args and is_builtins_expr(node.args[0]):
                return True
        return False

    def is_getattr_fn(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in getattr_aliases:
            return True
        if isinstance(node, ast.Attribute) and node.attr == "getattr" and is_builtins_expr(node.value):
            return True
        return False

    def is_import_module_fn(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in import_module_aliases:
            return True
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "import_module"
            and isinstance(node.value, ast.Name)
            and node.value.id in importlib_aliases
        ):
            return True
        if isinstance(node, ast.Call) and is_getattr_fn(node.func):
            tgt = _get_call_arg(node, 0, "object")
            attr = _eval_static_str(_get_call_arg(node, 1, "name"), str_env)
            if isinstance(tgt, ast.Name) and tgt.id in importlib_aliases and attr in ("import_module", "__import__"):
                return True
        return False

    def is_importlib_util_obj(node: ast.AST) -> bool:
        return _is_importlib_util_obj(node, importlib_aliases, importlib_util_aliases)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in BANNED_DYNAMIC_MODULES:
                    findings.append((node.lineno, f"금지 모듈 import: {alias.name}"))
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if mod in BANNED_DYNAMIC_MODULES:
                findings.append((node.lineno, f"금지 모듈 from-import: {node.module}"))
            if mod == "builtins":
                for alias in node.names:
                    if alias.name == "*":
                        findings.append((node.lineno, "from builtins import * 금지"))
                    elif alias.name in BANNED_ALL_NAMES or alias.name in ("__dict__", "__getattribute__"):
                        findings.append((node.lineno, f"builtins 금지 심볼 import: {alias.name}"))
            else:
                for alias in node.names:
                    if alias.name in BANNED_ALL_NAMES:
                        findings.append((node.lineno, f"금지 심볼 import: {alias.name}"))
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in BANNED_CALL_NAMES:
                findings.append((node.lineno, f"금지 내장 함수 참조: {node.id}"))
        elif isinstance(node, ast.Attribute):
            if node.attr == "__subclasses__":
                findings.append((node.lineno, "클래스 계층 탈출(__subclasses__) 접근 금지"))
            elif (
                node.attr == "__import__"
                and isinstance(node.value, ast.Name)
                and node.value.id in importlib_aliases
            ):
                findings.append((node.lineno, "importlib.__import__ 우회 참조 금지"))
            elif node.attr in ("__dict__", "__getattribute__") and is_builtins_expr(node.value):
                findings.append((node.lineno, f"builtins.{node.attr} 우회 접근 금지"))
            elif node.attr in BANNED_CALL_NAMES and is_builtins_expr(node.value):
                findings.append((node.lineno, f"builtins 속성 우회 접근: .{node.attr}"))
            elif (
                isinstance(node.value, ast.Name)
                and node.value.id in serializer_aliases
                and node.attr in ("load", "loads", "dump", "dumps")
            ):
                findings.append((node.lineno, f"금지 직렬화 호출 참조: {node.value.id}.{node.attr}"))
        elif isinstance(node, ast.Subscript):
            key = _eval_static_str(node.slice, str_env)
            if is_builtins_expr(node.value) or is_builtins_dict_expr(node.value):
                if key in BANNED_CALL_NAMES or key in ("__dict__", "__getattribute__"):
                    findings.append((node.lineno, f"__builtins__ 첨자 우회 접근: [{key!r}]"))
                elif key is None and is_builtins_dict_expr(node.value):
                    findings.append((node.lineno, "__builtins__.__dict__ 동적 키 접근 금지"))
            if is_sys_modules_expr(node.value):
                if key is not None:
                    root = key.split(".")[0]
                    if root in BANNED_DYNAMIC_MODULES or root == "builtins":
                        findings.append((node.lineno, f"sys.modules 금지 모듈 접근: [{key!r}]"))
                elif not allow_dynamic_sys_modules:
                    findings.append((node.lineno, "sys.modules 동적 키 접근 금지"))
        elif isinstance(node, ast.Call):
            fn = node.func
            # getattr(target, attr) — 위치 및 키워드 name= 지원
            if is_getattr_fn(fn):
                target_arg = _get_call_arg(node, 0, "object")
                attr_arg = _get_call_arg(node, 1, "name")
                attr_name = _eval_static_str(attr_arg, str_env)
                if attr_name in BANNED_ALL_NAMES:
                    findings.append((node.lineno, f"getattr 금지 심볼 우회: {attr_name!r}"))
                elif attr_name == "__subclasses__":
                    findings.append((node.lineno, "getattr 클래스 계층 탈출(__subclasses__) 우회 금지"))
                elif isinstance(target_arg, ast.Name) and target_arg.id in sys_aliases and attr_name == "modules":
                    findings.append((node.lineno, "getattr(sys, 'modules') 우회 접근 금지"))
                elif (
                    isinstance(target_arg, ast.Name)
                    and target_arg.id in importlib_aliases
                    and attr_name in ("import_module", "__import__")
                ):
                    findings.append((node.lineno, f"getattr(importlib, {attr_name!r}) 동적 임포트 우회"))
                elif target_arg is not None and is_builtins_expr(target_arg):
                    if attr_name is None or attr_name in ("__dict__", "__getattribute__"):
                        findings.append((node.lineno, "builtins 동적/반사 getattr 우회 금지"))
            # importlib.import_module(...) — 위치 및 키워드 name= 지원, 동적 인자 차단
            if is_import_module_fn(fn):
                mod_arg = _get_call_arg(node, 0, "name")
                if mod_arg is None:
                    findings.append((node.lineno, "인자 없는/비정형 import_module 호출"))
                else:
                    mod_name = _eval_static_str(mod_arg, str_env)
                    if mod_name is None:
                        findings.append((node.lineno, "동적 비정수 모듈명 import_module 호출 금지"))
                    elif mod_name.split(".")[0] in BANNED_DYNAMIC_MODULES:
                        findings.append((node.lineno, f"동적 금지 모듈 로드: import_module({mod_name!r})"))
            # builtins.get(...) / vars(builtins).get(...)
            if (
                isinstance(fn, ast.Attribute)
                and fn.attr == "get"
                and (is_builtins_expr(fn.value) or is_builtins_dict_expr(fn.value))
            ):
                key_val = _eval_static_str(_get_call_arg(node, 0, "key"), str_env)
                if key_val in BANNED_CALL_NAMES or key_val in ("__dict__", "__getattribute__"):
                    findings.append((node.lineno, f"builtins.get 우회 접근: ({key_val!r})"))
                elif key_val is None and is_builtins_dict_expr(fn.value):
                    findings.append((node.lineno, "builtins.__dict__.get 동적 키 접근 금지"))
            # dict.get(...) / dict.__getitem__(...)
            if _is_dict_lookup_call(node):
                mapping_arg, key_arg = node.args[0], node.args[1]
                key_val = _eval_static_str(key_arg, str_env)
                if is_builtins_expr(mapping_arg) or is_builtins_dict_expr(mapping_arg):
                    if key_val in BANNED_CALL_NAMES or key_val in ("__dict__", "__getattribute__"):
                        findings.append((node.lineno, f"dict 메서드를 통한 builtins 우회 접근: ({key_val!r})"))
                    elif key_val is None and is_builtins_dict_expr(mapping_arg):
                        findings.append((node.lineno, "dict 메서드를 통한 builtins 동적 키 접근 금지"))
                if is_sys_modules_expr(mapping_arg):
                    if key_val is not None:
                        root = key_val.split(".")[0]
                        if root in BANNED_DYNAMIC_MODULES or root == "builtins":
                            findings.append((node.lineno, f"dict 메서드를 통한 sys.modules 금지 모듈 접근: {key_val!r}"))
                    elif not allow_dynamic_sys_modules:
                        findings.append((node.lineno, "dict 메서드를 통한 sys.modules 동적 키 접근 금지"))
            # sys.modules.get(...)
            if isinstance(fn, ast.Attribute) and fn.attr == "get" and is_sys_modules_expr(fn.value):
                key_arg = _get_call_arg(node, 0, "key")
                key_val = _eval_static_str(key_arg, str_env)
                if key_val is not None:
                    root = key_val.split(".")[0]
                    if root in BANNED_DYNAMIC_MODULES or root == "builtins":
                        findings.append((node.lineno, f"sys.modules.get 금지 모듈 접근: {key_val!r}"))
                elif not allow_dynamic_sys_modules:
                    findings.append((node.lineno, "sys.modules.get 동적 키 접근 금지"))
            # operator.attrgetter(...)
            is_attrgetter = (isinstance(fn, ast.Name) and fn.id in attrgetter_aliases) or (
                isinstance(fn, ast.Attribute)
                and fn.attr == "attrgetter"
                and isinstance(fn.value, ast.Name)
                and fn.value.id in operator_aliases
            )
            if is_attrgetter:
                for arg in node.args:
                    attr_val = _eval_static_str(arg, str_env)
                    if attr_val is None or attr_val in BANNED_ALL_NAMES or attr_val in (
                        "import_module",
                        "__import__",
                        "__dict__",
                        "__getattribute__",
                        "__subclasses__",
                    ):
                        findings.append((node.lineno, f"operator.attrgetter 금지 속성 우회: {attr_val!r}"))
            # functools.partial(...)
            is_partial = (isinstance(fn, ast.Name) and fn.id in partial_aliases) or (
                isinstance(fn, ast.Attribute)
                and fn.attr == "partial"
                and isinstance(fn.value, ast.Name)
                and fn.value.id in functools_aliases
            )
            if is_partial and node.args:
                p_fn = node.args[0]
                if (
                    is_getattr_fn(p_fn)
                    or is_import_module_fn(p_fn)
                    or (isinstance(p_fn, ast.Name) and p_fn.id in BANNED_CALL_NAMES)
                ):
                    findings.append((node.lineno, "functools.partial 보안 우회 호출 금지"))
            # __loader__.load_module(...) / importlib.util.find_spec(...) / pkgutil.get_loader(...)
            if isinstance(fn, ast.Attribute) and fn.attr == "load_module" and isinstance(fn.value, ast.Name) and fn.value.id == "__loader__":
                mod_val = _eval_static_str(_get_call_arg(node, 0, "fullname"), str_env)
                if mod_val is None or mod_val.split(".")[0] in BANNED_SERIALIZER_MODULES:
                    findings.append((node.lineno, f"__loader__.load_module 우회 금지: {mod_val!r}"))
            is_find_spec = (isinstance(fn, ast.Name) and fn.id in find_spec_aliases) or (
                isinstance(fn, ast.Attribute) and fn.attr == "find_spec" and is_importlib_util_obj(fn.value)
            )
            if is_find_spec:
                mod_val = _eval_static_str(_get_call_arg(node, 0, "name"), str_env)
                if mod_val is None or mod_val.split(".")[0] in BANNED_DYNAMIC_MODULES:
                    findings.append((node.lineno, f"find_spec 금지 모듈 탐색: {mod_val!r}"))
            is_spec_from_file = (isinstance(fn, ast.Name) and fn.id in spec_from_file_aliases) or (
                isinstance(fn, ast.Attribute)
                and fn.attr == "spec_from_file_location"
                and is_importlib_util_obj(fn.value)
            )
            if is_spec_from_file:
                mod_val = _eval_static_str(_get_call_arg(node, 0, "name"), str_env)
                findings.append((node.lineno, f"spec_from_file_location 동적 파일 모듈 로드 금지: {mod_val!r}"))
            is_get_loader = (isinstance(fn, ast.Name) and fn.id in get_loader_aliases) or (
                isinstance(fn, ast.Attribute)
                and fn.attr == "get_loader"
                and isinstance(fn.value, ast.Name)
                and fn.value.id in pkgutil_aliases
            )
            if is_get_loader:
                mod_val = _eval_static_str(_get_call_arg(node, 0, "name"), str_env)
                if mod_val is None or mod_val.split(".")[0] in BANNED_DYNAMIC_MODULES:
                    findings.append((node.lineno, f"get_loader 금지 모듈 탐색: {mod_val!r}"))

    return sorted(set(findings))


def scan_engine_isolation_ast(source: str, filename: str = "<string>") -> list[tuple[int, str]]:
    """헤드리스 패키지 내 `ursina`/`panda3d`/`direct` 정적·동적 import를 검출한다."""
    tree = ast.parse(source, filename=filename)
    findings: list[tuple[int, str]] = []

    (
        builtins_aliases,
        _builtins_dict_aliases,
        _globals_dict_aliases,
        importlib_aliases,
        importlib_util_aliases,
        import_module_aliases,
        find_spec_aliases,
        spec_from_file_aliases,
        pkgutil_aliases,
        get_loader_aliases,
        getattr_aliases,
        sys_aliases,
        sys_modules_aliases,
        _operator_aliases,
        _attrgetter_aliases,
        _partial_aliases,
        str_env,
    ) = _collect_aliases(tree)

    def is_sys_modules_expr(node: ast.AST) -> bool:
        return _is_sys_modules_expr(
            node,
            sys_aliases,
            sys_modules_aliases,
            getattr_aliases,
            builtins_aliases,
            str_env,
        )

    def is_importlib_util_obj(node: ast.AST) -> bool:
        return _is_importlib_util_obj(node, importlib_aliases, importlib_util_aliases)

    def is_getattr_fn(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in getattr_aliases:
            return True
        if isinstance(node, ast.Attribute) and node.attr == "getattr":
            if isinstance(node.value, ast.Name) and node.value.id in builtins_aliases:
                return True
        return False

    def is_import_module_fn(node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in import_module_aliases:
            return True
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "import_module"
            and isinstance(node.value, ast.Name)
            and node.value.id in importlib_aliases
        ):
            return True
        if isinstance(node, ast.Call) and is_getattr_fn(node.func):
            tgt = _get_call_arg(node, 0, "object")
            attr = _eval_static_str(_get_call_arg(node, 1, "name"), str_env)
            if isinstance(tgt, ast.Name) and tgt.id in importlib_aliases and attr in ("import_module", "__import__"):
                return True
        return False

    # __import__ 별칭 수집
    dunder_import_aliases: set[str] = {"__import__"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            val = node.value
            is_imp = (isinstance(val, ast.Name) and val.id in dunder_import_aliases) or (
                isinstance(val, ast.Attribute)
                and val.attr == "__import__"
                and isinstance(val.value, ast.Name)
                and val.value.id in importlib_aliases
            )
            if is_imp:
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        dunder_import_aliases.add(tgt.id)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_ENGINE_MODULES:
                    findings.append((node.lineno, f"엔진 모듈 import 금지: {alias.name}"))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                root = node.module.split(".")[0]
                if root in FORBIDDEN_ENGINE_MODULES:
                    findings.append((node.lineno, f"엔진 모듈 from-import 금지: {node.module}"))
        elif isinstance(node, ast.Subscript) and is_sys_modules_expr(node.value):
            key = _eval_static_str(node.slice, str_env)
            if key is None:
                findings.append((node.lineno, "격리 패키지 내 sys.modules 동적 접근 금지"))
            elif key.split(".")[0] in FORBIDDEN_ENGINE_MODULES:
                findings.append((node.lineno, f"엔진 모듈 sys.modules 접근 금지: {key}"))
        elif isinstance(node, ast.Attribute):
            if (
                node.attr == "__import__"
                and isinstance(node.value, ast.Name)
                and node.value.id in importlib_aliases
            ):
                findings.append((node.lineno, "엔진 격리 패키지 내 importlib.__import__ 참조 금지"))
        elif isinstance(node, ast.Call):
            fn = node.func
            if is_getattr_fn(fn):
                tgt = _get_call_arg(node, 0, "object")
                attr = _eval_static_str(_get_call_arg(node, 1, "name"), str_env)
                if isinstance(tgt, ast.Name) and tgt.id in importlib_aliases and attr in ("import_module", "__import__"):
                    findings.append((node.lineno, f"엔진 격리 패키지 내 getattr(importlib, {attr!r}) 금지"))
                elif isinstance(tgt, ast.Name) and tgt.id in sys_aliases and attr == "modules":
                    findings.append((node.lineno, "엔진 격리 패키지 내 getattr(sys, 'modules') 금지"))
            is_dyn_imp = (
                is_import_module_fn(fn)
                or (isinstance(fn, ast.Name) and fn.id in dunder_import_aliases)
                or (
                    isinstance(fn, ast.Attribute)
                    and fn.attr == "__import__"
                    and isinstance(fn.value, ast.Name)
                    and fn.value.id in importlib_aliases
                )
            )
            if is_dyn_imp:
                mod_arg = _get_call_arg(node, 0, "name")
                mod_name = _eval_static_str(mod_arg, str_env)
                if mod_name is None:
                    findings.append((node.lineno, "엔진 격리 패키지 내 동적 import 금지"))
                elif mod_name.split(".")[0] in FORBIDDEN_ENGINE_MODULES:
                    findings.append((node.lineno, f"엔진 모듈 동적 로드 금지: {mod_name}"))
            if _is_dict_lookup_call(node) and is_sys_modules_expr(node.args[0]):
                key_val = _eval_static_str(node.args[1], str_env)
                if key_val is None or key_val.split(".")[0] in FORBIDDEN_ENGINE_MODULES:
                    findings.append((node.lineno, f"엔진 모듈 dict sys.modules 조회 금지: {key_val!r}"))
            if isinstance(fn, ast.Attribute) and fn.attr == "get" and is_sys_modules_expr(fn.value):
                key_val = _eval_static_str(_get_call_arg(node, 0, "key"), str_env)
                if key_val is None or key_val.split(".")[0] in FORBIDDEN_ENGINE_MODULES:
                    findings.append((node.lineno, f"엔진 모듈 sys.modules.get 금지: {key_val!r}"))
            is_find_spec = (isinstance(fn, ast.Name) and fn.id in find_spec_aliases) or (
                isinstance(fn, ast.Attribute) and fn.attr == "find_spec" and is_importlib_util_obj(fn.value)
            )
            is_spec_from_file = (isinstance(fn, ast.Name) and fn.id in spec_from_file_aliases) or (
                isinstance(fn, ast.Attribute)
                and fn.attr == "spec_from_file_location"
                and is_importlib_util_obj(fn.value)
            )
            is_get_loader = (isinstance(fn, ast.Name) and fn.id in get_loader_aliases) or (
                isinstance(fn, ast.Attribute)
                and fn.attr == "get_loader"
                and isinstance(fn.value, ast.Name)
                and fn.value.id in pkgutil_aliases
            )
            if is_spec_from_file:
                mod_val = _eval_static_str(_get_call_arg(node, 0, "name"), str_env)
                findings.append((node.lineno, f"엔진 격리 패키지 내 spec_from_file_location 금지: {mod_val!r}"))
            if is_find_spec or is_get_loader:
                mod_val = _eval_static_str(_get_call_arg(node, 0, "name"), str_env)
                if mod_val is None or mod_val.split(".")[0] in FORBIDDEN_ENGINE_MODULES:
                    findings.append((node.lineno, f"엔진 모듈 동적 탐색 금지: {mod_val!r}"))

    return sorted(set(findings))


def scan_version_tags_in_comments(source: str, filename: str = "<string>") -> list[tuple[int, str]]:
    """파이썬 주석 토큰 내 `[vX.X.X]` 태그 잔존 여부를 검사한다."""
    findings: list[tuple[int, str]] = []
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    for tok in tokens:
        if tok.type == tokenize.COMMENT and _VERSION_TAG_RE.search(tok.string):
            findings.append((tok.start[0], f"{filename}: {tok.string.strip()}"))
    return findings


def _resolve_event_kind_expr(node: ast.AST | None, event_enum_map: dict[str, str]) -> str | None:
    """이벤트 kind 표현식(문자열 리터럴, `EventKind.*`, `EventKind.*.value`)을 문자열 값으로 해석한다."""
    if node is None:
        return None
    const = _eval_static_str(node, None)
    if const is not None:
        return const
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "EventKind"
        and node.attr in event_enum_map
    ):
        return event_enum_map[node.attr]
    if (
        isinstance(node, ast.Attribute)
        and node.attr == "value"
        and isinstance(node.value, ast.Attribute)
        and isinstance(node.value.value, ast.Name)
        and node.value.value.id == "EventKind"
        and node.value.attr in event_enum_map
    ):
        return event_enum_map[node.value.attr]
    return None


def extract_make_event_calls(
    source: str,
    event_enum_map: dict[str, str],
    filename: str = "<string>",
) -> list[tuple[int, str | None, list[str], dict[str, ast.AST]]]:
    """소스 내 모든 `make_event(...)` 호출의 줄 번호, 해석된 kind, 키 목록, 키워드 AST 맵을 추출한다."""
    tree = ast.parse(source, filename=filename)
    calls: list[tuple[int, str | None, list[str], dict[str, ast.AST]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            is_make_ev = (isinstance(fn, ast.Name) and fn.id == "make_event") or (
                isinstance(fn, ast.Attribute) and fn.attr == "make_event"
            )
            if not is_make_ev:
                continue
            kind_node = _get_call_arg(node, 0, "kind")
            if kind_node is None:
                calls.append((node.lineno, None, [], {}))
                continue
            kind = _resolve_event_kind_expr(kind_node, event_enum_map)
            kw_map = {
                kw.arg: kw.value
                for kw in node.keywords
                if kw.arg is not None and not (not node.args and kw.arg == "kind")
            }
            calls.append((node.lineno, kind, list(kw_map), kw_map))
    return calls


def extract_make_events(
    source: str,
    event_enum_map: dict[str, str],
    filename: str = "<string>",
) -> list[tuple[int, str | None, list[str]]]:
    """소스 내 모든 `make_event(...)` 호출의 줄 번호, 해석된 kind, 페이로드 키를 추출한다."""
    return [
        (lineno, kind, keys)
        for lineno, kind, keys, _ in extract_make_event_calls(source, event_enum_map, filename=filename)
    ]


def extract_direct_game_event_calls(source: str, filename: str = "<string>") -> list[tuple[int, str]]:
    """`make_event`를 거치지 않는 직접 `GameEvent(...)` 생성 호출을 검출한다."""
    tree = ast.parse(source, filename=filename)
    calls: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if (isinstance(fn, ast.Name) and fn.id == "GameEvent") or (
                isinstance(fn, ast.Attribute) and fn.attr == "GameEvent"
            ):
                calls.append((node.lineno, ast.unparse(node)))
    return calls


def _is_noop_body(stmts: list[ast.stmt]) -> bool:
    """분기 본문이 비어 있거나 `pass` / `...` / 독스트링만 포함하는지 판별한다."""
    for st in stmts:
        if isinstance(st, ast.Pass):
            continue
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
            if st.value.value is Ellipsis or isinstance(st.value.value, str):
                continue
        return False
    return True


def _extract_kinds_from_expr(node: ast.AST, event_enum_map: dict[str, str]) -> set[str]:
    """비교 우변의 단일 값 또는 컬렉션 리터럴에서 이벤트 kind 집합을 추출한다."""
    out: set[str] = set()
    single = _resolve_event_kind_expr(node, event_enum_map)
    if single is not None:
        out.add(single)
        return out
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        for elt in node.elts:
            val = _resolve_event_kind_expr(elt, event_enum_map)
            if val is not None:
                out.add(val)
    return out


def _extract_kinds_from_test(test: ast.AST, event_enum_map: dict[str, str]) -> set[str]:
    """조건식(`==`, `in`, `or`, `and`) 내부에서 비교되는 이벤트 kind 집합을 추출한다."""
    out: set[str] = set()
    for node in ast.walk(test):
        if isinstance(node, ast.Compare):
            for op, comp in zip(node.ops, node.comparators):
                if isinstance(op, (ast.Eq, ast.In)):
                    out.update(_extract_kinds_from_expr(comp, event_enum_map))
    return out


def extract_handled_event_kinds(
    source: str,
    func_name: str,
    event_enum_map: dict[str, str],
    filename: str = "<string>",
) -> set[str]:
    """지정 함수 본문에서 실제 로직(non-pass)으로 분기 처리되는 이벤트 kind 문자열 집합을 추출한다."""
    tree = ast.parse(source, filename=filename)
    handled: set[str] = set()

    def scan_stmts(stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.If):
                if not _is_noop_body(stmt.body):
                    handled.update(_extract_kinds_from_test(stmt.test, event_enum_map))
                    scan_stmts(stmt.body)
                scan_stmts(stmt.orelse)
            elif hasattr(ast, "Match") and isinstance(stmt, ast.Match):
                for case in stmt.cases:
                    if not _is_noop_body(case.body):
                        for node in ast.walk(case.pattern):
                            if hasattr(ast, "MatchValue") and isinstance(node, ast.MatchValue):
                                val = _resolve_event_kind_expr(node.value, event_enum_map)
                                if val is not None:
                                    handled.add(val)
                        scan_stmts(case.body)
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                scan_stmts(stmt.body)
                scan_stmts(stmt.orelse)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                scan_stmts(stmt.body)
            elif isinstance(stmt, ast.Try):
                scan_stmts(stmt.body)
                for h in stmt.handlers:
                    scan_stmts(h.body)
                scan_stmts(stmt.orelse)
                scan_stmts(stmt.finalbody)
            else:
                for node in ast.walk(stmt):
                    if isinstance(node, ast.Dict):
                        for k in node.keys:
                            if k is not None:
                                val = _resolve_event_kind_expr(k, event_enum_map)
                                if val is not None:
                                    handled.add(val)

    target_funcs = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name
    ]
    for fn in target_funcs:
        scan_stmts(fn.body)
    return handled


_CATALOG_DICT_TO_TYPE = {
    "ENEMIES": "EnemyDef",
    "BIOMES": "BiomeDef",
    "STRUCTURES": "StructureDef",
    "ITEMS": "ItemDef",
    "BLOCKS": "BlockDef",
    "RECIPES": "RecipeDef",
    "SKILLS": "SkillDef",
}


def _match_catalog_dict(node: ast.AST, dict_env: dict[str, str]) -> str | None:
    """`ENEMIES`, `E`(별칭), `catalog.ENEMIES` 등을 카탈로그 Def 타입명으로 해석한다."""
    if isinstance(node, ast.Name):
        return _CATALOG_DICT_TO_TYPE.get(node.id) or dict_env.get(node.id)
    if isinstance(node, ast.Attribute) and node.attr in _CATALOG_DICT_TO_TYPE:
        return _CATALOG_DICT_TO_TYPE[node.attr]
    return None


def _infer_catalog_def_type(node: ast.AST, env: dict[str, str], dict_env: dict[str, str]) -> str | None:
    """표현식이 카탈로그 정의 객체(예: `ENEMIES[id]`, `catalog.ENEMIES.get(id)`)를 반환하는지 추론한다."""
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.Subscript):
        return _match_catalog_dict(node.value, dict_env)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
        return _match_catalog_dict(node.func.value, dict_env)
    return None


def _annotation_type_name(ann: ast.AST | None) -> str | None:
    if isinstance(ann, ast.Name) and ann.id in _CATALOG_DICT_TO_TYPE.values():
        return ann.id
    if isinstance(ann, ast.Constant) and ann.value in _CATALOG_DICT_TO_TYPE.values():
        return str(ann.value)
    return None


def _bind_comprehension_target(
    gen: ast.comprehension,
    comp_env: dict[str, str],
    dict_env: dict[str, str],
) -> None:
    """컴프리헨션/제너레이터의 루프 변수 타입을 `comp_env`에 바인딩한다."""
    if isinstance(gen.iter, ast.Call) and isinstance(gen.iter.func, ast.Attribute):
        dtype = _match_catalog_dict(gen.iter.func.value, dict_env)
        if dtype:
            if gen.iter.func.attr == "values" and isinstance(gen.target, ast.Name):
                comp_env[gen.target.id] = dtype
            elif (
                gen.iter.func.attr == "items"
                and isinstance(gen.target, ast.Tuple)
                and len(gen.target.elts) == 2
                and isinstance(gen.target.elts[1], ast.Name)
            ):
                comp_env[gen.target.elts[1].id] = dtype


def extract_catalog_field_refs(exclude_paths: set[Path] | None = None) -> dict[tuple[str, str], list[tuple[str, int]]]:
    """스코프별 수신자 추적으로 `(DefType, field_name) -> [(rel_path, lineno)]` 맵을 생성한다."""
    skip = {p.resolve() for p in (exclude_paths or set())}
    refs: dict[tuple[str, str], list[tuple[str, int]]] = {}

    def record(def_type: str, field: str, rel: str, lineno: int) -> None:
        refs.setdefault((def_type, field), []).append((rel, lineno))

    def scan_scope(
        stmts: list[ast.stmt],
        parent_env: dict[str, str],
        parent_dict_env: dict[str, str],
        rel: str,
    ) -> None:
        env = dict(parent_env)
        dict_env = dict(parent_dict_env)

        def visit_expr(expr: ast.AST, cur_env: dict[str, str] | None = None, cur_dict_env: dict[str, str] | None = None) -> None:
            e = env if cur_env is None else cur_env
            de = dict_env if cur_dict_env is None else cur_dict_env
            if isinstance(expr, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
                comp_env = dict(e)
                for gen in expr.generators:
                    visit_expr(gen.iter, comp_env, de)
                    _bind_comprehension_target(gen, comp_env, de)
                    for cond in gen.ifs:
                        visit_expr(cond, comp_env, de)
                visit_expr(expr.elt, comp_env, de)
                return
            if isinstance(expr, ast.DictComp):
                comp_env = dict(e)
                for gen in expr.generators:
                    visit_expr(gen.iter, comp_env, de)
                    _bind_comprehension_target(gen, comp_env, de)
                    for cond in gen.ifs:
                        visit_expr(cond, comp_env, de)
                visit_expr(expr.key, comp_env, de)
                visit_expr(expr.value, comp_env, de)
                return
            if isinstance(expr, ast.NamedExpr):
                visit_expr(expr.value, e, de)
                inferred = _infer_catalog_def_type(expr.value, e, de)
                if inferred:
                    e[expr.target.id] = inferred
                else:
                    e.pop(expr.target.id, None)
                return
            if isinstance(expr, ast.Attribute):
                visit_expr(expr.value, e, de)
                dtype = _infer_catalog_def_type(expr.value, e, de)
                if dtype:
                    record(dtype, expr.attr, rel, expr.lineno)
                return
            if (
                isinstance(expr, ast.Call)
                and isinstance(expr.func, ast.Name)
                and expr.func.id == "getattr"
                and len(expr.args) >= 2
            ):
                visit_expr(expr.args[0], e, de)
                dtype = _infer_catalog_def_type(expr.args[0], e, de)
                attr_name = _const_str(expr.args[1])
                if dtype and attr_name:
                    record(dtype, attr_name, rel, expr.lineno)
                for a in expr.args[1:]:
                    visit_expr(a, e, de)
                for kw in expr.keywords:
                    visit_expr(kw.value, e, de)
                return
            for child in ast.iter_child_nodes(expr):
                visit_expr(child, e, de)

        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn_env = dict(env)
                all_args = list(stmt.args.posonlyargs) + list(stmt.args.args) + list(stmt.args.kwonlyargs)
                for arg in all_args:
                    ann_t = _annotation_type_name(arg.annotation)
                    if ann_t:
                        fn_env[arg.arg] = ann_t
                    else:
                        fn_env.pop(arg.arg, None)
                scan_scope(stmt.body, fn_env, dict_env, rel)
            elif isinstance(stmt, ast.ClassDef):
                scan_scope(stmt.body, env, dict_env, rel)
            elif isinstance(stmt, ast.Assign):
                # 단순 버림 대입(`_ = ...`)은 실제 소비로 인정하지 않는다.
                is_discard = all(isinstance(t, ast.Name) and t.id == "_" for t in stmt.targets)
                if not is_discard:
                    visit_expr(stmt.value)
                inferred = _infer_catalog_def_type(stmt.value, env, dict_env)
                inferred_dict = _match_catalog_dict(stmt.value, dict_env)
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name):
                        if tgt.id == "_":
                            continue
                        if inferred:
                            env[tgt.id] = inferred
                        else:
                            env.pop(tgt.id, None)
                        if inferred_dict:
                            dict_env[tgt.id] = inferred_dict
                        else:
                            dict_env.pop(tgt.id, None)
            elif isinstance(stmt, ast.AnnAssign):
                is_discard = isinstance(stmt.target, ast.Name) and stmt.target.id == "_"
                if stmt.value is not None and not is_discard:
                    visit_expr(stmt.value)
                ann_t = _annotation_type_name(stmt.annotation)
                inferred = ann_t or (_infer_catalog_def_type(stmt.value, env, dict_env) if stmt.value else None)
                if isinstance(stmt.target, ast.Name) and stmt.target.id != "_":
                    if inferred:
                        env[stmt.target.id] = inferred
                    elif stmt.value is not None:
                        env.pop(stmt.target.id, None)
            elif isinstance(stmt, ast.Expr):
                # 버려지는 단독 속성 조회(`ENEMIES["slime"].biome`)는 실제 소비로 간주하지 않는다.
                if isinstance(stmt.value, ast.Attribute) or isinstance(stmt.value, ast.Constant):
                    continue
                visit_expr(stmt.value)
            elif isinstance(stmt, ast.For):
                visit_expr(stmt.iter)
                loop_env = dict(env)
                if isinstance(stmt.iter, ast.Call) and isinstance(stmt.iter.func, ast.Attribute):
                    dtype = _match_catalog_dict(stmt.iter.func.value, dict_env)
                    if dtype:
                        if stmt.iter.func.attr == "values" and isinstance(stmt.target, ast.Name):
                            loop_env[stmt.target.id] = dtype
                        elif (
                            stmt.iter.func.attr == "items"
                            and isinstance(stmt.target, ast.Tuple)
                            and len(stmt.target.elts) == 2
                            and isinstance(stmt.target.elts[1], ast.Name)
                        ):
                            loop_env[stmt.target.elts[1].id] = dtype
                elif isinstance(stmt.target, ast.Name):
                    loop_env.pop(stmt.target.id, None)
                scan_scope(stmt.body, loop_env, dict_env, rel)
                scan_scope(stmt.orelse, env, dict_env, rel)
            elif isinstance(stmt, ast.If):
                if isinstance(stmt.test, ast.Constant):
                    if bool(stmt.test.value):
                        scan_scope(stmt.body, env, dict_env, rel)
                    else:
                        scan_scope(stmt.orelse, env, dict_env, rel)
                else:
                    visit_expr(stmt.test)
                    scan_scope(stmt.body, env, dict_env, rel)
                    scan_scope(stmt.orelse, env, dict_env, rel)
            elif isinstance(stmt, ast.With):
                for item in stmt.items:
                    visit_expr(item.context_expr)
                scan_scope(stmt.body, env, dict_env, rel)
            elif isinstance(stmt, ast.Try):
                scan_scope(stmt.body, env, dict_env, rel)
                for h in stmt.handlers:
                    scan_scope(h.body, env, dict_env, rel)
                scan_scope(stmt.orelse, env, dict_env, rel)
                scan_scope(stmt.finalbody, env, dict_env, rel)
            elif isinstance(stmt, ast.While):
                if isinstance(stmt.test, ast.Constant) and not bool(stmt.test.value):
                    scan_scope(stmt.orelse, env, dict_env, rel)
                else:
                    visit_expr(stmt.test)
                    scan_scope(stmt.body, env, dict_env, rel)
                    scan_scope(stmt.orelse, env, dict_env, rel)
            else:
                for child in ast.iter_child_nodes(stmt):
                    visit_expr(child)

    for path in iter_python_files(PKG_ROOT):
        if path.resolve() in skip:
            continue
        rel = str(path.relative_to(REPO_ROOT))
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        scan_scope(tree.body, {}, {}, rel)
    return refs


def extract_tr_calls(
    source: str,
    filename: str = "<string>",
) -> tuple[list[tuple[int, str, set[str]]], list[tuple[int, str]]]:
    """소스에서 정적 `tr("key", ...)` 호출과 동적 `tr(expr)` 호출을 분리 추출한다."""
    tree = ast.parse(source, filename=filename)
    static_calls: list[tuple[int, str, set[str]]] = []
    dynamic_calls: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            is_tr = (isinstance(fn, ast.Name) and fn.id == "tr") or (
                isinstance(fn, ast.Attribute) and fn.attr == "tr"
            )
            if not is_tr or not node.args:
                continue
            key = _const_str(node.args[0])
            if key is not None:
                kw_names = {kw.arg for kw in node.keywords if kw.arg is not None}
                static_calls.append((node.lineno, key, kw_names))
            else:
                dynamic_calls.append((node.lineno, ast.unparse(node.args[0])))
    return static_calls, dynamic_calls


def extract_format_fields(template: str) -> set[str]:
    """`string.Formatter().parse`로 서식 지정자(`:.0f` 등)를 제외한 플레이스홀더 이름을 추출한다."""
    fields: set[str] = set()
    formatter = string.Formatter()
    for _, field_name, _, _ in formatter.parse(template):
        if field_name:
            base = field_name.split(".")[0].split("[")[0]
            if base:
                fields.add(base)
    return fields


def validate_format_specs(template: str) -> list[str]:
    """템플릿 내 모든 `format_spec`이 실제 Python `format(...)` 호출에서 유효한지 검사한다."""
    errors: list[str] = []
    formatter = string.Formatter()
    for _, field_name, format_spec, _ in formatter.parse(template):
        if field_name is None or not format_spec:
            continue
        ok = False
        for sample in (0, 1.5, "x"):
            try:
                format(sample, format_spec)
                ok = True
                break
            except (ValueError, TypeError):
                continue
        if not ok:
            errors.append(f"{{{field_name}:{format_spec}}}")
    return errors


def extract_string_constants_excluding_docstrings(
    source: str,
    filename: str = "<string>",
) -> list[tuple[int, str]]:
    """독스트링 및 f-string 조각을 제외한 실제 코드 문자열 리터럴 목록 `(lineno, value)`을 반환한다."""
    tree = ast.parse(source, filename=filename)
    skip_ids = _docstring_node_ids(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    skip_ids.add(id(part))
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip_ids:
            out.append((node.lineno, node.value))
    return out


def extract_hardcoded_korean_ui_strings(source: str, filename: str = "<string>") -> list[tuple[int, str]]:
    """UI 파일에서 `tr()`을 거치지 않고 직접 노출되는 한글 문자열 리터럴을 검출한다."""
    tree = ast.parse(source, filename=filename)
    doc_ids = _docstring_node_ids(tree)
    findings: list[tuple[int, str]] = []
    ui_widget_names = {"Text", "Button", "InputField"}
    ui_kw_names = {"text", "default_value", "tooltip"}

    def record_expr(expr: ast.AST, local_str_nodes: dict[str, tuple[int, str]]) -> None:
        for sub in ast.walk(expr):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and id(sub) not in doc_ids:
                if _HANGUL_RE.search(sub.value):
                    findings.append((sub.lineno, sub.value))
            elif isinstance(sub, ast.Name) and sub.id in local_str_nodes:
                findings.append(local_str_nodes[sub.id])

    def scan_scope(stmts: list[ast.stmt], parent_vars: dict[str, tuple[int, str]]) -> None:
        local_vars = dict(parent_vars)
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                scan_scope(stmt.body, local_vars)
                continue
            if isinstance(stmt, ast.Assign):
                sval = _const_str(stmt.value)
                if sval is not None and _HANGUL_RE.search(sval):
                    for tgt in stmt.targets:
                        if isinstance(tgt, ast.Name):
                            local_vars[tgt.id] = (stmt.value.lineno, sval)
                elif isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                    for tgt in stmt.targets:
                        if isinstance(tgt, ast.Name):
                            local_vars.pop(tgt.id, None)
                if any(isinstance(t, ast.Attribute) and t.attr == "text" for t in stmt.targets):
                    record_expr(stmt.value, local_vars)
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                sval = _const_str(stmt.value)
                if sval is not None and _HANGUL_RE.search(sval) and isinstance(stmt.target, ast.Name):
                    local_vars[stmt.target.id] = (stmt.value.lineno, sval)
            for node in ast.walk(stmt):
                if isinstance(node, ast.Call):
                    fn_name = (
                        node.func.id
                        if isinstance(node.func, ast.Name)
                        else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
                    )
                    if fn_name in ui_widget_names:
                        for kw in node.keywords:
                            if kw.arg in ui_kw_names:
                                record_expr(kw.value, local_vars)
                        for arg in node.args[:1]:
                            record_expr(arg, local_vars)
                    elif fn_name == "show_toast":
                        for arg in node.args[:1]:
                            record_expr(arg, local_vars)
                        for kw in node.keywords:
                            if kw.arg == "text":
                                record_expr(kw.value, local_vars)
                    elif fn_name in ("on_create_world",):
                        for arg in node.args:
                            record_expr(arg, local_vars)
                elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
                    for val in node.values[1:]:
                        if isinstance(val, ast.Constant) and isinstance(val.value, str) and id(val) not in doc_ids:
                            if _HANGUL_RE.search(val.value):
                                findings.append((val.lineno, val.value))
            # 중첩 블록 탐색
            if isinstance(stmt, ast.If):
                scan_scope(stmt.body, local_vars)
                scan_scope(stmt.orelse, local_vars)
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
                scan_scope(stmt.body, local_vars)
            elif isinstance(stmt, ast.Try):
                scan_scope(stmt.body, local_vars)
                for h in stmt.handlers:
                    scan_scope(h.body, local_vars)
                scan_scope(stmt.orelse, local_vars)
                scan_scope(stmt.finalbody, local_vars)

    scan_scope(tree.body, {})
    return sorted(set(findings))


def extract_duplicate_json_keys(raw_text: str) -> list[str]:
    """JSON 원문 텍스트 내 중복 키 목록을 검출한다."""
    dupes: list[str] = []

    def hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
        seen: set[str] = set()
        out: dict[str, object] = {}
        for k, v in pairs:
            if k in seen:
                dupes.append(k)
            seen.add(k)
            out[k] = v
        return out

    json.loads(raw_text, object_pairs_hook=hook)
    return dupes

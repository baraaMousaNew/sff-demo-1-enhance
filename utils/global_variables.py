"""Global variables: named values every test case can read as {{GLOBAL.<name>}}. You edit them in the Variables tab.

A variable has a value for every environment, values of its own for some environments, or both. A run against an
environment uses that environment's own value, and otherwise the value for every environment:

    payer_code        A001                    (every environment)
    payer_code@uat    B002                    (uat only: runs against uat read B002, every other one A001)

They are kept in resources/global_variables.json, in the project, so teammates and CI runs read the same values:

    {"version": 1, "variables": {"payer_code": {"value": "A001", "environments": {"uat": "B002"}}}}

Where {{GLOBAL.x}} works: XML and JSON templates, Test Data and Objective cells, Variable_Definitions, SQL file params,
and as an argument of a function: {{CUSTOM.fn(GLOBAL.x, 1)}}, {{DATE_ADD(GLOBAL.days)}}.

The environment of a run: GLOBALS_ENV when it is set (the E2E and Manual tabs set it from the URL they send to; set
but empty = no environment, so only the values for every environment are used), otherwise the 2.0 environment
picked in the Batch/Assertion tab or given to run_tests.py --new-env (test, dev, uat, stage, custom).
"""
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

GLOBALS_FILE_ENV = "SFF_GLOBALS_FILE"
GLOBALS_ENV = "GLOBALS_ENV"
FILE_VERSION = 1
PREFIX = "GLOBAL."
ENV_SEPARATOR = "@"
NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ENV_PATTERN = re.compile(r"^[a-z0-9_\-]+$")
# Environment names offered in the Variables tab: the 2.0 ones (as the Batch/Assertion tab names them), then 1.0.
KNOWN_ENVIRONMENTS = ("test", "dev", "uat", "stage", "custom", "pte", "production")

_REFERENCE = re.compile(r"\bGLOBAL\.([A-Za-z_][A-Za-z0-9_]*)")
_BLOCK = re.compile(r"\{\{([^}]+)\}\}")
# system_defaults.json URL keys -> environment names ("url" is the 2.0 test server)
_URL_KEY_ENV = {"url": "test", "dev_url": "dev", "uat_url": "uat", "stage_url": "stage", "pte_url": "pte",
                "production_url": "production"}


class GlobalVariableError(Exception):
    pass


class GlobalNotSetError(GlobalVariableError):
    pass


@dataclass
class GlobalVariable:
    value: Optional[str] = None                                   # every environment; None = no such value
    environments: Dict[str, str] = field(default_factory=dict)    # env -> that environment's own value

    def value_for(self, env: Optional[str]) -> Optional[str]:
        env = normalize_env(env)
        if env and env in self.environments:
            return self.environments[env]
        return self.value


def normalize_env(env: Optional[str]) -> str:
    return (env or "").strip().lower()


def default_globals_path() -> Path:
    """resources/global_variables.json of the project (in the built app: of the folder next to the exe)."""
    override = os.environ.get(GLOBALS_FILE_ENV)
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "resources" / "global_variables.json"
    return Path(__file__).resolve().parent.parent / "resources" / "global_variables.json"


# --- storage -------------------------------------------------------------------------------------------------------
_cache: Dict[Path, Tuple[float, Dict[str, GlobalVariable]]] = {}


def load_globals(path: Optional[Path] = None) -> Dict[str, GlobalVariable]:
    """Every saved variable. A missing file has none. Read again only when the file changes."""
    path = Path(path) if path else default_globals_path()
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        return {}
    cached = _cache.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        variables = {}
        for name, item in (data.get("variables") or {}).items():
            if isinstance(item, Mapping):
                value = item.get("value")
                envs = {normalize_env(k): str(v) for k, v in (item.get("environments") or {}).items()}
                variables[name] = GlobalVariable(None if value is None else str(value), envs)
            else:                                     # "name": "value" written by hand
                variables[name] = GlobalVariable(str(item))
    except Exception as e:
        raise GlobalVariableError(f"Can't read the global variables file {path}: {e}") from None
    _cache[path] = (mtime, variables)
    return variables


def save_globals(variables: Mapping[str, GlobalVariable], path: Optional[Path] = None) -> None:
    """Replace the whole file (sorted by name, so a change shows as a small diff)."""
    path = Path(path) if path else default_globals_path()
    data = {"version": FILE_VERSION, "variables": {}}
    for name in sorted(variables, key=str.lower):
        variable = variables[name]
        item = {}
        if variable.value is not None:
            item["value"] = variable.value
        if variable.environments:
            item["environments"] = dict(sorted(variable.environments.items()))
        data["variables"][name] = item
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".globals-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    _cache.pop(path, None)


def validate_variables(rows: Iterable[Tuple[str, str, List[Tuple[str, str]]]]) -> Dict[str, GlobalVariable]:
    """[(name, value for every environment, [(env, value), ...])] -> {name: GlobalVariable}.

    Blank rows are skipped. Raises ValueError for a bad or repeated name or environment, or a variable with no value.
    """
    result: Dict[str, GlobalVariable] = {}
    seen = set()
    for name, value, overrides in rows:
        name, value = (name or "").strip(), (value or "").strip()
        overrides = [(normalize_env(env), (v or "").strip()) for env, v in overrides or []]
        overrides = [(env, v) for env, v in overrides if env or v]
        if not name and not value and not overrides:
            continue
        if not name:
            raise ValueError("A variable has a value but no name.")
        if not NAME_PATTERN.match(name):
            raise ValueError(f"Variable name '{name}' can have only letters, digits and _, and cannot start with a "
                             f"digit (it is written as {{{{GLOBAL.{name}}}}}).")
        if name.lower() in seen:
            raise ValueError(f"Variable '{name}' is listed twice (names are not case-sensitive).")
        seen.add(name.lower())
        environments: Dict[str, str] = {}
        for env, env_value in overrides:
            if not env:
                raise ValueError(f"Variable '{name}' has an environment value with no environment.")
            if not ENV_PATTERN.match(env):
                raise ValueError(f"Variable '{name}': environment '{env}' can have only letters, digits, _ and -.")
            if env in environments:
                raise ValueError(f"Variable '{name}' has two values for environment '{env}'.")
            if not env_value:
                raise ValueError(f"Variable '{name}' has no value for environment '{env}'. Remove that line or "
                                 f"enter a value.")
            environments[env] = env_value
        if not value and not environments:
            raise ValueError(f"Variable '{name}' has no value. Remove the row or enter a value.")
        result[name] = GlobalVariable(value or None, environments)
    return result


# --- lookup --------------------------------------------------------------------------------------------------------
def current_env() -> str:
    """The environment the run targets ('' = none known). See the module docstring."""
    if GLOBALS_ENV in os.environ:
        return normalize_env(os.environ[GLOBALS_ENV])
    from utils.rest.base_url_resolver import NEW_SYSTEM, secret_env
    return secret_env(NEW_SYSTEM)


def env_from_url_label(label: Optional[str]) -> str:
    """The environment of a Manual/E2E tab URL choice: "new_system  ›  uat_url" -> "uat"; unknown -> ''."""
    key = (label or "").split("›")[-1].strip().lower()
    return _URL_KEY_ENV.get(key, "")


def env_from_url_choice(label: Optional[str], url: Optional[str], options: Iterable[Mapping]) -> str:
    """The environment of a URL picked from the list (options: [{"label", "url"}]); '' when the URL was typed or
    changed by hand, since then the environment is not known."""
    url = (url or "").strip()
    for option in options:
        if option.get("label") == label and str(option.get("url") or "").strip() == url:
            return env_from_url_label(label)
    return ""


def get_global(name: str, env: Optional[str] = None, variables: Optional[Mapping[str, GlobalVariable]] = None) -> str:
    """The variable's value for env (None = the run's environment, '' = no environment). Names ignore case."""
    env = current_env() if env is None else normalize_env(env)
    variables = load_globals() if variables is None else variables
    variable = variables.get(name)
    if variable is None:
        variable = next((v for k, v in variables.items() if k.lower() == name.lower()), None)
    if variable is None:
        raise GlobalNotSetError(f"Global variable '{name}' is not set. Add it in the Variables tab.")
    value = variable.value_for(env)
    if value is None:
        where = f"environment '{env}'" if env else "runs with no environment"
        raise GlobalNotSetError(f"Global variable '{name}' has no value for {where}. In the Variables tab, give it "
                                f"a value for every environment or one for {env or 'this run'}.")
    return value


def is_global_reference(expression: str) -> bool:
    return expression.strip().startswith(PREFIX) and bool(NAME_PATTERN.match(expression.strip()[len(PREFIX):]))


def resolve_expression(expression: str, env: Optional[str] = None) -> str:
    """One {{...}} expression without the braces: GLOBAL.x gives its value; any other expression comes back with each
    GLOBAL.x in it (e.g. a function argument) replaced by its value. Raises GlobalNotSetError."""
    if "GLOBAL." not in expression:
        return expression
    if is_global_reference(expression):
        return get_global(expression.strip()[len(PREFIX):], env)
    return _REFERENCE.sub(lambda m: get_global(m.group(1), env), expression)


def expand_globals(text, env: Optional[str] = None):
    """text with every {{GLOBAL.x}} replaced by the value, and GLOBAL.x inside other {{...}} expressions too, so
    {{CUSTOM.fn(GLOBAL.x)}} becomes {{CUSTOM.fn(<value>)}} for the evaluator that follows. Raises GlobalNotSetError."""
    if not isinstance(text, str) or "GLOBAL." not in text:
        return text

    def replace(match):
        inner = match.group(1)
        if "GLOBAL." not in inner:
            return match.group(0)
        if is_global_reference(inner):
            return get_global(inner.strip()[len(PREFIX):], env)
        return "{{" + resolve_expression(inner, env) + "}}"

    return _BLOCK.sub(replace, text)

"""What the web app must keep to (docs/plans/web_app.md, section 4), as functions that list what breaks it. The safety checks and tests ask them.

    import_problems(scripts)         only scripts/web_app/ loads a web framework, and it loads nothing from the AI side
    listen_problems(scripts)         one fixed address, 127.0.0.1, with no option or setting for it
    write_problems(scripts)          only the calls guard.py names may be sent; each thing that writes (WRITES) has one place in the service and one in the core
    sign_in_problems(scripts)        one file reaches the sign-in service, one place says who a request is from, and every cookie is out of a script's reach
    access_problems(scripts)         whatever a screen shows was first cut down to what this person may see (access.py), in one place
    page_problems(built files)       the built pages load nothing from another address, and run no text as code
    source_problems(web)             the pages' own source gives every name to the browser as text, and links only inside the app
    service_problems(root, word)     nothing git holds, and no code here, names one sign-in service. Your own sign_in values may, until they are staged
    package_problems(root)           browser packages: exact versions, checksums, one registry, and no package runs code of its own

Reads files, and what is staged of one of them, through git. Imports no web library, and nothing from the AI side.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
from pathlib import Path

from .app_settings import AI_SIDE, _imports

APP_DIR = "web_app"
FRAMEWORK = {"fastapi", "starlette", "uvicorn"}
ONLY_HOST = "127.0.0.1"
# written in the built files but never opened: names of file formats, and the help page React's own errors mention
NAMES_NOT_LOADED = ("http://www.w3.org/2000/svg", "http://www.w3.org/1999/xlink", "http://www.w3.org/1998/Math/MathML", "http://www.w3.org/XML/1998/namespace",
                    "http://c2pa.org/manifest", "https://react.dev/errors/")
ADDRESS = re.compile(r"(?:https?|wss?)://[^\s\"'`<>)]*")
LOADS = re.compile(r"""\b(?:src|href|action|srcset)\s*=\s*["']?([^"'\s>]+)""")
EXACT = re.compile(r"\d+\.\d+\.\d+")
REGISTRY = "https://registry.npmjs.org/"
OWN_SCRIPTS = {"check", "build"}                         # what package.json may run: never one npm starts by itself, such as postinstall
INSTALLS = re.compile(r"\bnpm(?:\.cmd)?[\"',\s]+(?:ci|install|i|add|update)\b[^\n]*|\b(?:npx|pnpm|yarn)\b[^\n]*")


def import_problems(scripts: Path) -> list[str]:
    problems = []
    for path in sorted(p for p in scripts.rglob("*.py") if "__pycache__" not in p.parts):
        rel = path.relative_to(scripts).as_posix()
        in_app = rel.startswith(f"{APP_DIR}/")
        for name in _imports(path):
            top = name.split(".")[0]
            if top in FRAMEWORK and not in_app:
                problems.append(f"{rel} imports {name}; only scripts/{APP_DIR}/ may")
            if in_app and top in AI_SIDE:
                problems.append(f"{rel} imports {name}; the web app must not load the AI side")
    return problems


STARTS = ["desk.py", "main.py"]


def listen_problems(scripts: Path) -> list[str]:
    """The address is one fixed text in guard.py, and each server started is given it by name: the app's own, and the page of the two commands that need a sign-in."""
    problems, started = [], []
    guard = ast.parse((scripts / APP_DIR / "guard.py").read_text(encoding="utf-8"))
    hosts = [ast.unparse(n.value) for n in ast.walk(guard) if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "HOST" for t in n.targets)]
    if hosts != [repr(ONLY_HOST)]:
        problems.append(f"guard.py sets HOST to {hosts}, not once to {ONLY_HOST}")
    for path in sorted((scripts / APP_DIR).glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "uvicorn.Server" and [ast.unparse(a.func) if isinstance(a, ast.Call) else "" for a in node.args] == ["uvicorn.Config"]:
                continue                                 # what it is given is looked at below
            if isinstance(node, ast.Call) and ast.unparse(node.func).startswith("uvicorn."):
                started.append(path.name)
                given = {k.arg: ast.unparse(k.value) for k in node.keywords}
                if given.get("host") != "HOST" or given.get("access_log") != "False" or None in given:
                    problems.append(f"{path.name}:{node.lineno} starts a server without host=HOST and access_log=False")
            if path.name != "guard.py" and isinstance(node, ast.Name) and node.id == "HOST" and isinstance(node.ctx, ast.Store):
                problems.append(f"{path.name}:{node.lineno} changes HOST")
            if isinstance(node, (ast.Name, ast.Attribute)) and ast.unparse(node) in ("os.environ", "os.getenv", "environ", "getenv"):
                problems.append(f"{path.name}:{node.lineno} reads the environment")
            if isinstance(node, ast.Constant) and node.value in ("--host", "--port", "0.0.0.0", "::", "localhost"):
                problems.append(f"{path.name}:{node.lineno} names {node.value!r}")
    if sorted(started) != STARTS:
        problems.append(f"servers are started in {started}, not once each in {STARTS}")
    return problems


PERSONS = {"model_writeback", "pbi_items", "pbi_review", "signing", "ledger", "ledger_store", "snapshots", "kept", "identity", "postgres_store", "postgres_tables"}      # what the service must reach only through lineage_review, lineage_signing, description_screens, description_review, description_asking and description_publish
# what writes: the core's function -> the one file of the service that calls it, and what it may call itself, once. Nothing else of the two modules writes
WRITES = {"lineage_review": ("session.py", {"sign": "signing.commit", "withdraw": "signing.revoke"}),
          "description_review": ("descriptions.py", {"sign": "signing.commit", "edit": "pbi_review.edit", "reject": "pbi_review.reject_powerbi_draft",
                                                       "write": "pbi_review.write", "keep": "pbi_review.reword"}),
          "description_asking": ("asking.py", {"earlier": "practice_model.made_earlier"}),
          "description_publish": ("publishing.py", {"write": "model_writeback.write_plan", "put_back": "model_writeback.write_plan"})}
CHANGES = re.compile(r"commit|revoke|made_earlier|pbi_review\.(?!mark$)|signing\._|\.append_|(?<!plan_)write(?!back)|model_writeback\.(?:_(?!sha$)|log_refusal)")      # a call that could change something


def write_problems(scripts: Path) -> list[str]:
    problems, routes, asked = [], [], {f"{module}.{does}": [] for module, (_, does_) in WRITES.items() for does in does_}
    guard = ast.parse((scripts / APP_DIR / "guard.py").read_text(encoding="utf-8"))
    fixed = {t.id: n.value for n in guard.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}

    def text(node: ast.expr) -> str:
        """A path as it is written, or as the constant of guard.py that it names."""
        node = fixed.get(node.id, node) if isinstance(node, ast.Name) else node
        return node.value if isinstance(node, ast.Constant) else ast.unparse(node)
    allowed = [text(n) for name in ("POSTS", "SIGN_POSTS") for n in fixed[name].elts]
    for path in sorted((scripts / APP_DIR).glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                called = ast.unparse(node.func)
                if called == "app.post":
                    routes.append(text(node.args[0]))
                elif called.startswith("app.") and called not in ("app.get", "app.exception_handler"):
                    problems.append(f"{path.name}:{node.lineno} adds something to the service with {called}")
                elif called in asked:
                    asked[called].append(path.name)
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                named = [a.name for a in node.names] + ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                problems += [f"{path.name}:{node.lineno} imports {n}" for n in named if n.split(".")[-1] in PERSONS]
    if sorted(routes) != sorted(allowed):
        problems.append(f"the service takes {sorted(routes)}, and guard.py lets {sorted(allowed)} through")
    problems += [f"{does} is called in {places}, not once in {WRITES[does.split('.')[0]][0]}" for does, places in asked.items() if places != [WRITES[does.split(".")[0]][0]]]
    for module, (_, does) in WRITES.items():
        review = ast.parse((scripts / "countersign_core" / f"{module}.py").read_text(encoding="utf-8"))
        found = sorted((f.name, ast.unparse(n.func)) for f in review.body if isinstance(f, ast.FunctionDef) for n in ast.walk(f)
                       if isinstance(n, ast.Call) and ast.unparse(n.func) != "_write" and CHANGES.search(ast.unparse(n.func)))
        if found != sorted((f, call) for f, call in does.items()):
            problems.append(f"{module}.py writes in {found}, not once each in {sorted(does.items())}")
    return problems


NETWORK = {"urllib.request", "http.client", "socket", "ssl", "requests", "httpx", "aiohttp", "urllib3", "jwt"}
COOKIES = {"names.session": ("'strict'", "'/'"), "names.trip": ("'lax'", "BACK")}      # by its name in sign_in.Cookies: SameSite, and where it is sent


CHOOSES = {"countersign_core/description_review.py", "countersign_core/lineage_review.py", "countersign_core/lineage_signing.py"}           # where the role a person picked is used


SETTINGS = "governance/organization.yml"
SIGN_IN = re.compile(r"^sign_in:.*\n(?:[ \t]+.*\n|[ \t]*\n)*", re.M)            # the block, up to the next line that starts at the left


def staged(root: Path, rel: str) -> str:
    """The file as it is staged in git, which is the committed one while nothing is staged. Raises OSError when git can't say, for whatever reason."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}         # none may point it somewhere else
    try:
        done = subprocess.run(["git", "show", f":{rel}"], cwd=root, env=env, capture_output=True, timeout=60)
        if done.returncode == 0:
            return done.stdout.decode("utf-8")
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        pass
    raise OSError(f"git can't say what is staged of {rel}")


def service_problems(root: Path, word: str) -> list[str]:
    """Where word, the name of one sign-in service, stands. Everything is read from the working copy, except the sign_in block of organization.yml: that one is read as
    it is staged. So the values a person typed there for their own computer fail nothing, and staging or committing them does."""
    problems = []
    for path in sorted(p for folder in ("scripts", "governance", "web/src", "tests") for p in (root / folder).rglob("*")):
        rel = path.relative_to(root).as_posix()
        if not path.is_file() or path.suffix not in (".py", ".yml", ".ts", ".tsx", ".css") or path.name == "check_ai_safety.py" or rel.startswith("governance/private/"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if rel == SETTINGS:
            text = SIGN_IN.sub("", text.replace("\r\n", "\n").rstrip("\n") + "\n", count=1)
        if word in text.lower():
            problems.append(f"{rel} names one sign-in service")
    try:
        kept = SIGN_IN.search(staged(root, SETTINGS).replace("\r\n", "\n").rstrip("\n") + "\n")
    except OSError as e:
        return [*problems, f"{e}, so nobody knows whether it names a sign-in service"]
    if kept is None:
        problems.append(f"{SETTINGS}, as staged, has no sign_in block that can be read")
    elif word in kept[0].lower():
        problems.append(f"the sign_in values staged or committed in {SETTINGS} name one sign-in service. They are for one computer: take them out of git")
    return problems


def sign_in_problems(scripts: Path) -> list[str]:
    problems, said_who, opened = [], [], []
    for path in sorted(p for p in scripts.rglob("*.py") if "__pycache__" not in p.parts and p.name != "check_ai_safety.py"):
        rel, tree = path.relative_to(scripts).as_posix(), ast.parse(path.read_text(encoding="utf-8"))
        in_app = rel.startswith(f"{APP_DIR}/")
        if in_app and rel != f"{APP_DIR}/oidc_client.py":
            problems += [f"{rel} imports {name}; only oidc_client.py may reach the sign-in service" for name in _imports(path)
                         if name in NETWORK or name.split(".")[0] in NETWORK]
        for f in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            for node in [n for n in ast.walk(f) if isinstance(n, ast.Call)]:
                called = ast.unparse(node.func)
                if called == "web_identity.during" and (f.name != "signs_here" or [ast.unparse(a) for a in node.args] != ["None"]):     # nobody: it claims nothing
                    said_who.append(f"{rel}:{f.name}")
                if called == "web_identity.using" and rel not in CHOOSES:
                    problems.append(f"{rel}:{node.lineno} picks the role somebody signs in")
                if rel == f"{APP_DIR}/oidc_client.py" and called.endswith("_opener.open"):
                    opened.append(f.name)
        for node in [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("set_cookie", "delete_cookie")]:
            name, given = ast.unparse(node.args[0]) if node.args else "", {k.arg: ast.unparse(k.value) for k in node.keywords}
            if not in_app or name not in COOKIES or given.get("httponly") != "True" or (given.get("samesite"), given.get("path")) != COOKIES[name]:
                problems.append(f"{rel}:{node.lineno} sets a cookie that a script can read, or that goes somewhere else")
    if said_who != [f"{APP_DIR}/session.py:during"]:
        problems.append(f"who a request is from is said in {said_who}, not once in session.py")
    if opened != ["_send"]:
        problems.append(f"oidc_client.py opens an address in {opened}, not once in _send")
    return problems


# In the web app, what gives everything there is, and the only functions that may use it. main.py's one only names patterns, in the window it was started from, and
# _everything gives IDs only, to tell the audit trail that somebody asked for one they may not see
EVERYTHING = {"lineage_view.build": ["session.py:_everything", "session.py:_seen"], "lineage_seen.limited": ["session.py:_seen"], "lineage_signing.seen_by": ["session.py:_seen"],
              "access.asking": ["session.py:_asking"], "lineage_signing.load": ["main.py:who_sees_what", "session.py:_read", "session.py:_shown", "session.py:again"],
              "self._newest": ["session.py:__init__", "session.py:_everything", "session.py:_forget", "session.py:reading"], "lineage_seen.models_of": ["main.py:who_sees_what"],
              "description_screens.load": ["descriptions.py:_state"], "description_screens.every_id": ["session.py:looked_for"]}
NOT_LOADED = {"lineage_rules", "lineage_graph", "lineage_readers", "lineage_store", "lineage_service", "lineage_usage", "lineage_outside", "lineage_scene", "lineage_layout",
              "lineage_draw", "warehouse_store", "scan_store", "pbip_model", "model_rules", "model_drafting", "model_pieces"}       # each would be a second way to a model, a table or a count


def access_problems(scripts: Path) -> list[str]:
    problems, used = [], {name: set() for name in EVERYTHING}
    for path in sorted((scripts / APP_DIR).glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        problems += [f"{path.name} imports {n}, which knows nothing of who is asking" for n in sorted({n.split(".")[-1] for n in _named(tree)} & NOT_LOADED)]
        inside = {id(n): f.name for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for n in ast.walk(f)}      # the innermost comes last
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and ast.unparse(node) in used:
                used[ast.unparse(node)].add(f"{path.name}:{inside.get(id(node), '')}")
        for route in [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and any(_shows_a_model(d) for d in f.decorator_list)]:
            for node in ast.walk(route):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "session" and node.attr.startswith("_") \
                        or isinstance(node, ast.Name) and node.id in ("lineage_signing", "lineage_seen", "lineage_review", "description_screens", "description_review", "description_publish", "description_asking", "ai_drafts"):
                    problems.append(f"{path.name}:{node.lineno} asks the core past session.py")
    problems += [f"{name} is used in {sorted(places)}, not only in {EVERYTHING[name]}" for name, places in used.items() if sorted(places) != EVERYTHING[name]]
    for name, asks in (("lineage_signing", {"access.asking", "seen_by"}), ("description_screens", {"access.asking", "_may_see"})):
        module = ast.parse((scripts / "countersign_core" / f"{name}.py").read_text(encoding="utf-8"))
        load = next(f for f in module.body if isinstance(f, ast.FunctionDef) and f.name == "load")
        if not asks <= {ast.unparse(n.func) for n in ast.walk(load) if isinstance(n, ast.Call)}:
            problems.append(f"{name}.load doesn't ask who is asking")
    return problems


def _named(tree: ast.AST) -> list[str]:
    return [a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names] + \
           [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]


def _shows_a_model(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and bool(node.args) and ast.unparse(node.func).startswith("app.") \
        and (isinstance(node.args[0], ast.Name) or any(part in ast.unparse(node.args[0]) for part in ("/api/lineage", "/api/descriptions")))


def page_problems(files: dict[str, bytes]) -> list[str]:
    """files: every built file by name."""
    problems = []
    for name, data in sorted(files.items()):
        text = data.decode("utf-8", "replace")
        problems += [f"{name} names {address}" for address in sorted(set(ADDRESS.findall(text))) if address not in NAMES_NOT_LOADED]
        if name.endswith(".html"):
            problems += [f"{name} loads {address}" for address in LOADS.findall(text) if not re.match(r"/(?!/)", address)]
            if re.search(r"<script(?![^>]*\bsrc=)|<style|\bon\w+\s*=|\bstyle\s*=", text):
                problems.append(f"{name} holds a script or a style of its own")
        if name.endswith(".css") and re.search(r"@import|url\(\s*[\"']?(?!/(?!/))", text):
            problems.append(f"{name} loads something that isn't one of the app's own files")
        if name.endswith(".js") and re.search(r"\beval\s*\(|\bnew Function\b|\bimportScripts\b|\bserviceWorker\b", text):
            problems.append(f"{name} runs text as code, or keeps running in the background")
    return problems


AS_CODE = re.compile(r"dangerouslySetInnerHTML|\b(?:innerHTML|outerHTML|insertAdjacentHTML|srcDoc|srcdoc|DOMParser|createContextualFragment|eval)\b|document\.write|new Function")
OWN_LINKS = re.compile(r'\{(?:to|COVERAGE|DECISIONS|DESCRIPTIONS|PUBLISH|TRAIL|toMap\([\w.]*\)|toTable\([\w.]+\)|to(?:Description|Together)\([\w.]+\))\}|"#content"')


def source_problems(web: Path) -> list[str]:
    problems = []
    for path in sorted(p for p in (web / "src").rglob("*") if p.suffix in (".ts", ".tsx")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            problems += [f"{path.name}:{number} turns text into page or code ({word})" for word in AS_CODE.findall(line)]
            problems += [f"{path.name}:{number} links to something other than the app's own pages" for link in re.findall(r"\bhref=(\{[^}]*\}|\S+)", line) if not OWN_LINKS.match(link)]
    return problems


def package_problems(root: Path) -> list[str]:
    web = root / "web"
    package = json.loads((web / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((web / "package-lock.json").read_text(encoding="utf-8"))
    problems = []
    listed = {kind: package.get(kind, {}) for kind in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "overrides") if package.get(kind)}
    for kind, packages in listed.items():
        problems += [f"package.json: {name} is {version!r}, not one exact version" for name, version in packages.items() if not EXACT.fullmatch(str(version))]
        if lock["packages"][""].get(kind, {}) != packages:
            problems.append(f"package-lock.json was made from other {kind}")
    for name in sorted(set(package.get("scripts", {})) - OWN_SCRIPTS):
        problems.append(f"package.json has the script {name!r}")
    for name, entry in lock["packages"].items():
        if name and not (EXACT.match(entry.get("version", "")) and entry.get("resolved", "").startswith(REGISTRY) and entry.get("integrity", "").startswith("sha512-")):
            problems.append(f"package-lock.json: {name} has no exact version, checksum or registry address")
    if "ignore-scripts=true" not in (web / ".npmrc").read_text(encoding="utf-8").split():
        problems.append("web/.npmrc doesn't turn install scripts off")
    # every place that could install: each one must say so itself as well
    places = [*sorted(root.glob("*.ps1")), *sorted((root / ".github" / "workflows").glob("*.y*ml")), root / "scripts" / "build_web.py"]
    found = [(p.name, line) for p in places for line in INSTALLS.findall(_no_comments(p))]
    problems += [f"{name} installs with {line.strip()[:60]!r}, not npm ci --ignore-scripts" for name, line in found
                 if not re.match(r"npm[\"',\s]+ci\b", line) or "--ignore-scripts" not in line]
    if not found:
        problems.append("no place installs the packages, so nothing was checked")
    return problems


def _no_comments(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        tree = ast.parse(text)
        return "\n".join(ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call))
    text = re.sub(r"<#.*?#>", "", text, flags=re.S) if path.suffix == ".ps1" else text
    return "\n".join(re.sub(r"(?:^|\s)#.*", "", line) for line in text.splitlines())

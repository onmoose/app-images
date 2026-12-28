#!/usr/bin/env python3
"""Build one image from images/<name>/upstream.yml, probe it, and optionally push it.

    python3 tools/build.py <name>                  # build + probe, load into the local docker
    python3 tools/build.py <name> --push           # build + probe, then push with SBOM and provenance
    python3 tools/build.py <name> --push --if-exists skip
    python3 tools/build.py <name> --check-tag      # also fail if the tag is already published

The probe is the moose sandbox: --cap-drop ALL and no-new-privileges, once as root
and once as a non-root uid, plus a scan for file capabilities. An image that fails
it is never pushed. See README.md for the upstream.yml format.

An image comes from one of four kinds of source, named by the first key of upstream.yml:
  repo:      a git commit of upstream's repo (most images)
  source:    `own`: no upstream, the folder holds our own source (moose-terminal)
  npm:       a version of an npm package, which our Dockerfile installs
  release:   a version of a GitHub release, which our Dockerfile downloads
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

import yaml

import provider_check
import terminal_checks

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = "ghcr.io/onmoose"
SOURCE_REPO = "https://github.com/onmoose/app-images"
NONROOT = "10001:10001"
# The first key names the kind. Each kind needs these keys.
KINDS = {
    "repo": ("repo", "ref_type", "ref", "commit", "revision", "license"),
    "source": ("source", "revision", "license"),
    "npm": ("npm", "version", "revision", "license"),
    "release": ("release", "version", "revision", "license"),
}


def die(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd, **kw):
    print("+ " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def load(name):
    path = os.path.join(ROOT, "images", name, "upstream.yml")
    if not os.path.isfile(path):
        die(f"{path} not found")
    with open(path) as f:
        spec = yaml.safe_load(f)
    kind = next(iter(spec), None) if isinstance(spec, dict) else None
    if kind not in KINDS:
        die(f"{path}: the first key must be one of {', '.join(KINDS)}")
    spec["kind"] = kind
    missing = [k for k in KINDS[kind] if k not in spec]
    if missing:
        die(f"{path}: missing {', '.join(missing)}")
    if kind == "repo":
        if not re.fullmatch(r"[a-z0-9.-]+", str(spec.get("host", "github.com"))):
            die(f"{path}: host must be a bare host name, like tangled.org")
        if spec["ref_type"] not in ("branch", "tag"):
            die(f"{path}: ref_type must be branch or tag")
        if not re.fullmatch(r"[0-9a-f]{40}", str(spec["commit"])):
            die(f"{path}: commit must be a full 40-character SHA")
    else:
        # Only a git source has upstream files to build from, so the rest use our Dockerfile.
        for key in ("host", "context", "dockerfile"):
            if key in spec:
                die(f"{path}: {key}: works only with repo:")
    if kind == "source" and spec["source"] != "own":
        die(f"{path}: source: must be own")
    if kind == "release" and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", str(spec["release"])):
        die(f"{path}: release: must be owner/name of a GitHub repo")
    # YAML reads 1.10 as the number 1.1, so a version must come back as text.
    # A release tag may carry a lowercase prefix, such as openai/codex's rust-v0.177.1.
    if kind in ("npm", "release") and not (isinstance(spec["version"], str)
                                           and re.fullmatch(r"(?:[a-z][a-z0-9]*-)?v?[0-9][0-9A-Za-z.+-]*", spec["version"])):
        die(f"{path}: version: must be one exact version, like 1.2.3 or rust-v0.177.1 (quote one with a single dot: \"1.10\")")
    if not isinstance(spec["revision"], int) or spec["revision"] < 1:
        die(f"{path}: revision must be a whole number from 1")
    for want in (spec.get("probe") or {}).get("expect") or []:
        if (not isinstance(want, dict) or not isinstance(want.get("path"), str)
                or not isinstance(want.get("contains"), str)):
            die(f"{path}: every probe.expect entry needs path: and contains:")
    if "dockerfile" not in spec and not os.path.isfile(os.path.join(ROOT, "images", name, "Dockerfile")):
        die(f"{path}: no dockerfile: field and no Dockerfile in the folder")
    problem = provider_check.problem(name, spec)
    if problem:
        die(f"{path}: {problem}")
    return spec


def upstream_url(spec):
    """Where the source lives. GitHub unless upstream.yml sets `host:` (Tangled, for one)."""
    return f"https://{spec.get('host', 'github.com')}/{spec['repo']}"


def image_tag(spec):
    # Our own source has no upstream version, so its tag is the revision alone.
    if spec["kind"] == "source":
        return str(spec["revision"])
    if spec["kind"] == "repo":
        version = spec["ref"] if spec["ref_type"] == "tag" else f"git-{spec['commit'][:7]}"
    else:
        version = spec["version"]
    return f"{version}-moose.{spec['revision']}"


def this_commit():
    """This repo's commit, for the labels of an image with no upstream commit."""
    r = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else "unknown"


def labels(name, spec):
    common = {
        "org.opencontainers.image.source": SOURCE_REPO,
        "org.opencontainers.image.version": image_tag(spec),
        "org.opencontainers.image.licenses": spec["license"],
    }
    kind = spec["kind"]
    if kind == "repo":
        return {**common,
                "org.opencontainers.image.revision": spec["commit"],
                "org.opencontainers.image.description": f"Built by moose from {upstream_url(spec).removeprefix('https://')} at {spec['commit'][:7]}",
                "io.onmoose.upstream.repo": upstream_url(spec),
                "io.onmoose.upstream.commit": spec["commit"]}
    common["org.opencontainers.image.revision"] = this_commit()
    if kind == "source":
        return {**common, "org.opencontainers.image.description": f"Built by moose from its own source in images/{name}"}
    if kind == "npm":
        return {**common,
                "org.opencontainers.image.description": f"Built by moose for the npm package {spec['npm']} {spec['version']}",
                "io.onmoose.upstream.npm": spec["npm"],
                "io.onmoose.upstream.version": str(spec["version"])}
    return {**common,
            "org.opencontainers.image.description": f"Built by moose from the {spec['release']} release {spec['version']}",
            "io.onmoose.upstream.repo": f"https://github.com/{spec['release']}",
            "io.onmoose.upstream.version": str(spec["version"])}


def fetch(spec, dest):
    """Fetch exactly the pinned commit, nothing else."""
    run(["git", "init", "-q", dest])
    run(["git", "-C", dest, "fetch", "-q", "--depth", "1", f"{upstream_url(spec)}.git", spec["commit"]])
    # An annotated tag has its own SHA. Fetching it still works, but the labels would then name
    # the tag object, not the commit, and Renovate later swaps in the commit for no real change.
    kind = subprocess.run(["git", "-C", dest, "cat-file", "-t", spec["commit"]],
                          capture_output=True, text=True, check=True).stdout.strip()
    if kind != "commit":
        die(f"commit: {spec['commit']} is a {kind}, not a commit. Use the SHA on the `refs/tags/<ref>^{{}}` line of `git ls-remote`.")
    run(["git", "-C", dest, "checkout", "-q", "FETCH_HEAD"])


def build_args(name, spec, src, ref, cache, push):
    folder = os.path.join(ROOT, "images", name)
    dockerfile = os.path.join(src, spec["dockerfile"]) if "dockerfile" in spec else os.path.join(folder, "Dockerfile")
    # The build context is upstream's source; our own files (an nginx.conf) come in as `packaging`.
    # With no upstream source (own, npm, release), the context is this folder too.
    context = os.path.join(src, spec.get("context", ".")) if src else folder
    cmd = ["docker", "buildx", "build", "--platform", "linux/amd64", "-f", dockerfile, "-t", ref,
           "--build-context", f"packaging={folder}"]
    for k, v in labels(name, spec).items():
        cmd += ["--label", f"{k}={v}"]
    # An npm or release image installs the version upstream.yml pins, so the Dockerfile gets it.
    if spec["kind"] in ("npm", "release"):
        cmd += ["--build-arg", f"VERSION={spec['version']}"]
    for k, v in (spec.get("build_args") or {}).items():
        cmd += ["--build-arg", f"{k}={v}"]
    if cache == "gha":
        cmd += ["--cache-from", f"type=gha,scope={name}", "--cache-to", f"type=gha,mode=max,scope={name}"]
    if push:
        cmd += ["--push", "--sbom=true", "--provenance=mode=max"]
    else:
        cmd += ["--load"]
    return cmd + [context]


def tag_exists(ref):
    return subprocess.run(["docker", "buildx", "imagetools", "inspect", ref],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def file_caps(ref):
    """Files carrying file capabilities. Under cap_drop: ALL the kernel refuses to exec them."""
    cid = subprocess.run(["docker", "create", ref], check=True, capture_output=True, text=True).stdout.strip()
    try:
        proc = subprocess.Popen(["docker", "export", cid], stdout=subprocess.PIPE)
        found = []
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            for member in tar:
                if "SCHILY.xattr.security.capability" in member.pax_headers:
                    found.append("/" + member.name)
        proc.wait()
        return found
    finally:
        subprocess.run(["docker", "rm", "-f", cid], stdout=subprocess.DEVNULL)


def start_services(services, network):
    """Start a probe's companion containers (a database, ...) on their own network,
    so the app container under test can reach them by name. These containers are
    plain helpers, not part of what the sandbox flags are proving: only the app
    container runs --cap-drop ALL / no-new-privileges / as root and as uid 10001.
    """
    run(["docker", "network", "create", network], stdout=subprocess.DEVNULL)
    names = []
    for svc in services:
        name = f"{network}-{svc['name']}"
        cmd = ["docker", "run", "-d", "--name", name, "--network", network,
               "--network-alias", svc["name"]]
        for k, v in (svc.get("env") or {}).items():
            cmd += ["-e", f"{k}={v}"]
        run(cmd + [svc["image"]], stdout=subprocess.DEVNULL)
        names.append(name)
        wait_ready(name, svc.get("ready") or {})
    return names


def wait_ready(name, ready):
    """Poll a companion's readiness command (docker exec) until it exits 0, or just
    sleep a fixed wait when the service needs no such check.
    """
    cmd = ready.get("cmd")
    timeout = ready.get("timeout", 30)
    if not cmd:
        time.sleep(timeout)
        return
    deadline = time.time() + timeout
    while time.time() < deadline:
        if subprocess.run(["docker", "exec", name] + cmd,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            return
        time.sleep(1)
    die(f"probe service {name} never became ready")


def stop_services(names, network):
    for name in names:
        subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["docker", "network", "rm", network], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def base_revision(name, spec):
    """The number of the moose-terminal image this one builds on, or None. moose-terminal itself is its own base."""
    if name == "moose-terminal":
        return spec["revision"]
    try:
        with open(os.path.join(ROOT, "images", name, "Dockerfile"), encoding="utf-8") as f:
            m = re.search(r"^FROM\s+ghcr\.io/onmoose/moose-terminal:(\d+)", f.read(), re.M)
    except OSError:
        return None
    return int(m.group(1)) if m else None


class Sandbox:
    """The `docker run` line of an app under moose's sandbox. The probe and the provider check share it."""
    nonroot = NONROOT

    @staticmethod
    def args(name, user, probe, network=None, projects=False):
        uid = user.split(":")[0]
        cmd = ["docker", "run", "-d", "--name", name, "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges:true", "--user", user]
        if network:
            cmd += ["--network", network]
        for k, v in (probe.get("env") or {}).items():
            cmd += ["-e", f"{k}={v}"]
        for path in probe.get("tmpfs") or []:
            cmd += ["--tmpfs", f"{path}:mode=1777"]
        # moose creates every data bind and chowns it to the runtime identity; a tmpfs owned by that uid stands in for it.
        # Docker mounts a tmpfs noexec by default, but a data bind on a box is not, so `exec` keeps the two the same
        # (a terminal app installs its CLI into the home and runs it from there).
        for path in probe.get("data") or []:
            cmd += ["--tmpfs", f"{path}:uid={uid},gid={uid},mode=0755,exec"]
        if projects:
            # moose binds /moose/projects for a terminal app and chowns it to the runtime identity. Without
            # it the page has no place to make a project, so the terminal checks could not start a session.
            cmd += ["--tmpfs", f"/moose/projects:uid={uid},gid={uid},mode=0755"]
        return cmd


def probe_one(ref, probe, identity, network=None, image=None, terminal=False, base=None):
    user = "0:0" if identity == "root" else NONROOT
    name = f"probe-{os.getpid()}-{identity}"
    cmd = Sandbox.args(name, user, probe, network, projects=terminal)
    port = probe.get("port")
    if port:
        cmd += ["-p", f"127.0.0.1::{port}"]
    run(cmd + [ref], stdout=subprocess.DEVNULL)
    try:
        start = time.time()
        deadline = start + probe.get("timeout", 60)
        url = None
        want_log = probe.get("log")
        problem = None

        def finish(why):
            # The app answers. A terminal app now gets the checks of tools/terminal_checks.py.
            if not (terminal and port):
                return True, why
            box = terminal_checks.Box(name, user, host[0])
            checked, lines = terminal_checks.run_checks(box, image, base)
            print(f"--- terminal checks as {identity} ---\n" + "\n".join(lines), flush=True)
            return (True, why) if checked else (False, f"{why}, but a terminal check failed")

        while time.time() < deadline:
            state = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name],
                                   capture_output=True, text=True).stdout.strip()
            if state != "true":
                return False, "container exited"
            answer = None
            if not port:
                # Nothing to ask, so "still up after settle seconds" is the pass.
                if time.time() - start >= probe.get("settle", 15):
                    answer = "still running"
            else:
                if url is None:
                    host = subprocess.run(["docker", "port", name, str(port)], capture_output=True, text=True).stdout.split()
                    url = f"http://{host[0]}{probe.get('path', '/')}" if host else None
                if url:
                    try:
                        with urllib.request.urlopen(url, timeout=3) as r:
                            answer = f"HTTP {r.status}"
                    except urllib.error.HTTPError as e:
                        if e.code < 500:
                            answer = f"HTTP {e.code}"
                    except (urllib.error.URLError, ConnectionError, TimeoutError):
                        pass
                if answer and probe.get("expect"):
                    # An answer is not enough when the page must carry a feature.
                    # Each entry names a path and a string its body must hold.
                    missing = []
                    for want in probe["expect"]:
                        try:
                            with urllib.request.urlopen(f"http://{host[0]}{want['path']}", timeout=3) as r:
                                body = r.read().decode("utf-8", "replace")
                            if want["contains"] not in body:
                                missing.append(f"{want['path']} lacks {want['contains']!r}")
                        except urllib.error.HTTPError as e:
                            missing.append(f"{want['path']}: HTTP {e.code}")
                        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
                            missing.append(f"{want['path']}: {e}")
                    if missing:
                        problem = "; ".join(missing)
                        answer = None
            if answer and want_log:
                # The app can answer even when a start step failed (a failure is only a warning), so also wait for the line that says it worked.
                out = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
                if want_log in out.stdout + out.stderr:
                    return finish(f"{answer}, log has {want_log!r}")
            elif answer:
                return finish(answer)
            time.sleep(2)
        if problem:
            return False, f"the app answered but {problem}"
        if want_log:
            return False, f"timed out waiting for the app to answer and log {want_log!r}"
        return False, "timed out waiting for the app to answer"
    finally:
        logs = subprocess.run(["docker", "logs", "--tail", "30", name], capture_output=True, text=True)
        print(f"--- last log lines as {identity} ---\n{logs.stdout}{logs.stderr}".rstrip(), flush=True)
        subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def probe(ref, spec, image=None):
    p = spec.get("probe") or {}
    ok = True
    # A capped file only breaks the container when it is exec'd. The one we know is exec'd
    # is the entrypoint/command binary; others are listed, and the run probes below catch
    # any capped helper the app runs while it boots.
    caps = file_caps(ref)
    cfg = json.loads(subprocess.run(["docker", "image", "inspect", "-f", "{{json .Config}}", ref],
                                    check=True, capture_output=True, text=True).stdout)
    argv = (cfg.get("Entrypoint") or []) + (cfg.get("Cmd") or [])
    start = argv[0] if argv else ""
    fatal = [c for c in caps if c == start or os.path.basename(c) == start]
    if fatal:
        print(f"FAIL the start binary has file capabilities (won't exec under cap_drop: ALL): {', '.join(fatal)}")
        ok = False
    else:
        print("ok   start binary has no file capabilities")
    for c in caps:
        if c not in fatal:
            print(f"info file capabilities on {c} (fails if the app execs it)")
    # A terminal app starts through the moose-terminal start script. Only those get the checks.
    terminal = "/opt/moose-terminal/start.sh" in argv
    base = base_revision(image, spec) if terminal else None
    if not terminal:
        print("skip terminal checks: the image does not start through /opt/moose-terminal/start.sh")
    elif not p.get("port"):
        # start.sh always runs the page server on a port, so a terminal app with no probe.port would
        # skip every check and look green. That is a mistake in upstream.yml, so it fails.
        print("FAIL a terminal app (it starts through /opt/moose-terminal/start.sh) needs probe.port, or no terminal check can run")
        ok = False
    must = p.get("as", ["root", "nonroot"])
    services = p.get("services") or []
    network = f"probe-net-{os.getpid()}" if services else None
    service_names = []
    try:
        if services:
            service_names = start_services(services, network)
        for identity in ("root", "nonroot"):
            passed, why = probe_one(ref, p, identity, network=network, image=image, terminal=terminal, base=base)
            mark = "ok  " if passed else ("FAIL" if identity in must else "info")
            print(f"{mark} as {identity}: {why}")
            if not passed and identity in must:
                ok = False
        block = spec.get("provider_check")
        for identity in must if block else []:
            began = time.time()
            passed, lines = provider_check.run_identity(image, block, p, identity, argv, Sandbox, ref)
            print(f"--- provider check as {identity} ({time.time() - began:.0f} s) ---\n" + "\n".join(lines), flush=True)
            ok = ok and passed
    finally:
        if services:
            stop_services(service_names, network)
    return ok


def summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as f:
            f.write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--if-exists", choices=("fail", "skip"), default="fail")
    ap.add_argument("--check-tag", action="store_true", help="apply --if-exists without pushing")
    ap.add_argument("--cache", choices=("none", "gha"), default="none")
    args = ap.parse_args()

    spec = load(args.name)
    tag = image_tag(spec)
    remote = f"{REGISTRY}/{args.name}:{tag}"
    what = {"repo": lambda: f"{spec['repo']}@{spec['commit'][:7]}", "source": lambda: "own source",
            "npm": lambda: f"npm {spec['npm']}@{spec['version']}",
            "release": lambda: f"release {spec['release']}@{spec['version']}"}[spec["kind"]]()
    print(f"{args.name}: {what} -> {remote}")

    # A published tag is never overwritten: the catalog pins digests, and a rebuild is a new revision.
    # --check-tag applies the same rule on a pull request, before anything is pushed.
    if (args.push or args.check_tag) and tag_exists(remote):
        if args.if_exists == "fail":
            die(f"{remote} already exists. Bump revision: in upstream.yml to publish a rebuild.")
        if args.push:
            print(f"{remote} already exists, skipping")
            return

    work = tempfile.mkdtemp(prefix=f"app-images-{args.name}-")
    try:
        src = None
        if spec["kind"] == "repo":
            src = os.path.join(work, "src")
            fetch(spec, src)
            # Timestamps come from the upstream commit, so the probed build and the pushed build match.
            epoch = subprocess.run(["git", "-C", src, "log", "-1", "--format=%ct"],
                                   check=True, capture_output=True, text=True).stdout.strip()
        else:
            # No upstream commit: the folder's last commit here. A folder not committed yet uses now.
            epoch = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%ct", "--", f"images/{args.name}"],
                                   capture_output=True, text=True).stdout.strip() or str(int(time.time()))
        os.environ["SOURCE_DATE_EPOCH"] = epoch
        local = f"app-images/{args.name}:probe"
        run(build_args(args.name, spec, src, local, args.cache, push=False))
        if not probe(local, spec, args.name):
            summary([f"### {args.name}: probe FAILED", "", "Not pushed."])
            die("probe failed, not pushing")
        if not args.push:
            summary([f"### {args.name}: built and probed", "", f"Would publish `{remote}`."])
            return
        meta = os.path.join(work, "meta.json")
        run(build_args(args.name, spec, src, remote, args.cache, push=True) + ["--metadata-file", meta])
        with open(meta) as f:
            digest = json.load(f)["containerimage.digest"]
        print(f"pushed {remote}@{digest}")
        summary([f"### {args.name}: published", "", f"`{remote}@{digest}`"])
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as f:
                f.write(f"ref={REGISTRY}/{args.name}@{digest}\n")
    finally:
        shutil.rmtree(work, ignore_errors=True)
        subprocess.run(["docker", "image", "rm", f"app-images/{args.name}:probe"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
